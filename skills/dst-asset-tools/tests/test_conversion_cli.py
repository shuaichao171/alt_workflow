"""PNG/FEV conversion contracts using synthetic files and injected save failures."""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import xml.etree.ElementTree as ET
import zlib

ROOT = Path(__file__).resolve().parents[1]


def load_tool(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / 'tools' / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


png2tex = load_tool('png2tex')
fev_extract = load_tool('fev_extract')
import cli_output
import ktex


def png_fixture():
    def chunk(tag, data):
        return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', zlib.crc32(tag + data))
    row = b'\0' + bytes((160, 80, 40, 128)) * 2
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 2, 2, 8, 6, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(row * 2)) + chunk(b'IEND', b''))


def fev_fixture():
    def chunk(tag, data):
        return tag + struct.pack('<I', len(data)) + data + (b'\0' if len(data) % 2 else b'')
    def string(value):
        data = value.encode('ascii') + b'\0'
        return struct.pack('<I', len(data)) + data
    body = (b'FEV ' + chunk(b'FMT ', struct.pack('<I', 0x450000))
            + chunk(b'LIST', b'PROJ' + chunk(b'OBCT', struct.pack('<I', 1))
                    + chunk(b'PROP', string('synthetic'))
                    + chunk(b'LGCY', string('master') + string('set_sfx') + string('sample.wav'))))
    return b'RIFF' + struct.pack('<I', len(body)) + body


class ConversionCliTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.png, self.fev = self.root / 'source.png', self.root / 'source.fev'
        self.png.write_bytes(png_fixture())
        self.fev.write_bytes(fev_fixture())

    def run_cli(self, tool, *args):
        return subprocess.run([sys.executable, '-B', str(ROOT / 'tools' / (tool + '.py')),
                               *map(str, args)], cwd=self.root, capture_output=True, timeout=20)

    def call_main(self, tool, *args):
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            status = tool.main(list(map(str, args)))
        return status, stdout.getvalue(), stderr.getvalue()

    def snapshot(self):
        return {p.name: p.read_bytes() for p in self.root.iterdir() if p.is_file()}

    def assert_rejected(self, tool, *args):
        before = self.snapshot()
        result = self.run_cli(tool, *args)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, b'')
        self.assertNotIn(b'Traceback', result.stderr)
        self.assertEqual(self.snapshot(), before)

    def test_png_defaults_and_declared_formats(self):
        result = self.run_cli('png2tex', self.png)
        self.assertEqual(result.returncode, 0, result.stderr)
        texture = ktex.KTex.parse(self.png.with_suffix('.tex').read_bytes())
        self.assertEqual(texture.fmt, ktex.FORMAT_DXT5)
        self.assertEqual([(m[0], m[1]) for m in texture.mips], [(2, 2), (1, 1)])
        raw = texture.decode_mip(0, unpremultiply_alpha=False)
        self.assertLess(abs(raw[0] - 80), 6)  # Default alpha premultiplication affects stored RGB.
        result = self.run_cli('png2tex', '--no-premultiply', self.png, 'straight.tex')
        self.assertEqual(result.returncode, 0, result.stderr)
        raw = ktex.KTex.parse((self.root / 'straight.tex').read_bytes()).decode_mip(0, False)
        self.assertLess(abs(raw[0] - 160), 6)
        for fmt, alpha in (('rgb', 255), ('rgba', 128)):
            with self.subTest(fmt=fmt):
                result = self.run_cli('png2tex', '--no-mips', self.png, '--fmt', fmt, fmt + '.tex')
                self.assertEqual(result.returncode, 0, result.stderr)
                texture = ktex.KTex.parse((self.root / (fmt + '.tex')).read_bytes())
                self.assertEqual(len(texture.mips), 1)
                self.assertEqual(texture.decode_mip(), bytes((160, 80, 40, alpha)) * 4)
        self.assertEqual(self.png.read_bytes(), png_fixture())

    def test_fev_summary_default_and_options_before_after_input(self):
        before = self.snapshot()
        result = self.run_cli('fev_extract', self.fev)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b"project: 'synthetic'", result.stdout)
        self.assertEqual(self.snapshot(), before)
        result = self.run_cli('fev_extract', '--fdp', 'result.fdp', self.fev, '--json', 'result.json')
        self.assertEqual(result.returncode, 0, result.stderr)
        summary = json.loads((self.root / 'result.json').read_text(encoding='utf-8'))
        self.assertEqual(summary['project'], 'synthetic')
        self.assertEqual(summary['waveforms'], ['sample.wav'])
        project = ET.fromstring((self.root / 'result.fdp').read_text(encoding='utf-8'))
        self.assertEqual(project.get('name'), 'synthetic')
        self.assertEqual(project.find('wavebank/waveform').get('file'), 'sample.wav')
        self.assertEqual(self.fev.read_bytes(), fev_fixture())

    def test_dash_filenames_after_sentinel_and_repeated_options(self):
        (self.root / '-source.png').write_bytes(png_fixture())
        result = self.run_cli('png2tex', '--fmt', 'rgb', '--fmt', 'rgba', '--no-mips',
                              '--', '-source.png', '-result.tex')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(ktex.KTex.parse((self.root / '-result.tex').read_bytes()).fmt,
                         ktex.FORMAT_RGBA8888)
        (self.root / '-source.fev').write_bytes(fev_fixture())
        result = self.run_cli('fev_extract', '--json=-result.json', '--', '-source.fev')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads((self.root / '-result.json').read_text())['project'], 'synthetic')

    def test_unknown_abbreviated_missing_and_extra_arguments_do_not_write(self):
        (self.root / 'keep.tex').write_bytes(b'keep texture')
        (self.root / 'keep.json').write_bytes(b'keep json')
        png_cases = [(), ('--fmt',), (self.png, '--fmt'), (self.png, '--fmt', 'other'),
                     (self.png, '--no-mip'), (self.png, '--f', 'rgba'),
                     (self.png, '--no-premul'), (self.png, 'keep.tex', 'extra.tex'),
                     (self.png, '--mystery', 'keep.tex')]
        fev_cases = [(), (self.fev, '--json'), (self.fev, '--fdp'),
                     (self.fev, '--jsson', 'keep.json'), (self.fev, '--js', 'keep.json'),
                     (self.fev, '--fd', 'keep.fdp'), (self.fev, 'extra.fev'),
                     (self.fev, '--json', 'keep.json', 'extra')]
        for tool, cases in (('png2tex', png_cases), ('fev_extract', fev_cases)):
            for args in cases:
                with self.subTest(tool=tool, args=args):
                    self.assert_rejected(tool, *args)

    def test_same_and_normalized_input_output_paths_are_refused(self):
        (self.root / 'sub').mkdir()
        for suffix, tool in (('png', 'png2tex'), ('fev', 'fev_extract')):
            aliases = ['source.' + suffix, 'sub/../source.' + suffix]
            if os.name == 'nt':
                aliases.append('SOURCE.' + suffix.upper())
            for alias in aliases:
                with self.subTest(tool=tool, alias=alias):
                    if tool == 'png2tex':
                        self.assert_rejected(tool, self.png, alias, '--fmt', 'rgba')
                    else:
                        for option in ('--json', '--fdp'):
                            self.assert_rejected(tool, self.fev, option, alias)

    def test_hardlink_input_alias_and_fev_output_collision(self):
        alias = self.root / 'alias.out'
        try:
            os.link(self.png, alias)
        except OSError:
            self.skipTest('Filesystem hardlinks unavailable')
        self.assert_rejected('png2tex', self.png, alias)
        alias.unlink()
        os.link(self.fev, alias)
        self.assert_rejected('fev_extract', self.fev, '--json', 'new.json', '--fdp', alias)
        alias.unlink()
        first, second = self.root / 'one.json', self.root / 'two.fdp'
        first.write_bytes(b'old result')
        os.link(first, second)
        self.assert_rejected('fev_extract', self.fev, '--json', first, '--fdp', second)
        self.assert_rejected('fev_extract', self.fev, '--json', 'same.out', '--fdp', './same.out')

    def test_symlink_identities_and_independent_link_replacement(self):
        alias = self.root / 'alias.out'
        try:
            alias.symlink_to(self.png)
        except OSError:
            self.skipTest('File symlink permission unavailable')
        self.assert_rejected('png2tex', self.png, alias)
        alias.unlink()
        alias.symlink_to(self.fev)
        self.assert_rejected('fev_extract', self.fev, '--fdp', alias)
        alias.unlink()
        previous = self.root / 'previous.json'
        previous.write_bytes(b'previous')
        alias.symlink_to(previous)
        self.assert_rejected('fev_extract', self.fev, '--json', previous, '--fdp', alias)
        result = self.run_cli('fev_extract', self.fev, '--json', alias)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(alias.is_symlink())
        self.assertEqual(previous.read_bytes(), b'previous')

    @unittest.skipUnless(os.name == 'nt', 'Windows directory junction semantics')
    def test_junction_aliases_are_checked_without_forbidding_independent_outputs(self):
        target, alias = self.root / 'real', self.root / 'alias'
        target.mkdir()
        (target / 'source.png').write_bytes(png_fixture())
        (target / 'source.fev').write_bytes(fev_fixture())
        environment = dict(os.environ, CONVERSION_TEST_ALIAS=str(alias), CONVERSION_TEST_TARGET=str(target))
        created = subprocess.run(['powershell.exe', '-NoProfile', '-Command',
            'New-Item -ItemType Junction -Path $env:CONVERSION_TEST_ALIAS '
            '-Target $env:CONVERSION_TEST_TARGET -ErrorAction Stop | Out-Null'],
            env=environment, capture_output=True, timeout=15)
        if created.returncode:
            self.skipTest('Windows directory junction unavailable')
        self.addCleanup(alias.rmdir)
        self.assert_rejected('png2tex', target / 'source.png', alias / 'source.png')
        self.assert_rejected('fev_extract', target / 'source.fev', '--json', alias / 'source.fev')
        self.assert_rejected('fev_extract', self.fev, '--json', target / 'new.out', '--fdp', alias / 'new.out')
        result = self.run_cli('png2tex', self.png, alias / 'result.tex', '--fmt', 'rgba')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(ktex.KTex.parse((target / 'result.tex').read_bytes()).fmt, ktex.FORMAT_RGBA8888)

    def test_all_identities_are_checked_before_parse_or_serialization(self):
        first = self.root / 'keep.json'
        first.write_bytes(b'keep')
        with mock.patch.object(png2tex, 'read_png') as read:
            status, stdout, _ = self.call_main(png2tex, self.png, self.png)
            self.assertEqual((status, stdout), (1, ''))
            read.assert_not_called()
        with mock.patch.object(fev_extract.fev, 'extract') as parse:
            for destinations in ((first, self.fev), (first, first)):
                status, stdout, _ = self.call_main(fev_extract, self.fev,
                    '--json', destinations[0], '--fdp', destinations[1])
                self.assertEqual((status, stdout), (1, ''))
            parse.assert_not_called()
        self.assertEqual(first.read_bytes(), b'keep')

    def test_generation_errors_leave_all_old_outputs_unchanged(self):
        texture, report, project = (self.root / name for name in ('old.tex', 'old.json', 'old.fdp'))
        for path in (texture, report, project):
            path.write_bytes(b'keep')
        before = self.snapshot()
        cases = [
            (png2tex, [self.png, texture], png2tex.ktex.KTex, 'to_bytes', ValueError('encoding failed')),
            (fev_extract, [self.fev, '--json', report, '--fdp', project],
             fev_extract.fev, 'extract', ValueError('parse failed')),
            (fev_extract, [self.fev, '--json', report, '--fdp', project],
             fev_extract.json, 'dumps', TypeError('JSON failed')),
            (fev_extract, [self.fev, '--json', report, '--fdp', project],
             fev_extract.fev, 'to_fdp_skeleton', ValueError('FDP failed'))]
        for tool, args, target, attribute, failure in cases:
            with self.subTest(stage=attribute), mock.patch.object(target, attribute, side_effect=failure):
                status, stdout, _ = self.call_main(tool, *args)
            self.assertEqual((status, stdout), (1, ''))
            self.assertEqual(self.snapshot(), before)

    def test_independent_existing_outputs_update_without_writing_other_hardlink(self):
        output, other = self.root / 'result.tex', self.root / 'keep.tex'
        output.write_bytes(b'old texture')
        try:
            os.link(output, other)
        except OSError:
            self.skipTest('Filesystem hardlinks unavailable')
        result = self.run_cli('png2tex', self.png, output, '--fmt', 'rgba')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(other.read_bytes(), b'old texture')
        self.assertEqual(output.read_bytes()[:4], b'KTEX')
        report, project = self.root / 'result.json', self.root / 'result.fdp'
        report.write_bytes(b'old json')
        project.write_bytes(b'old fdp')
        result = self.run_cli('fev_extract', self.fev, '--json', report, '--fdp', project)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(report.read_text())['project'], 'synthetic')
        self.assertEqual(ET.fromstring(project.read_text()).get('name'), 'synthetic')

    def test_partial_temp_write_and_replace_failure_preserve_existing_output(self):
        output = self.root / 'result.tex'
        output.write_bytes(b'old texture')
        unrelated = self.root / '.conversion-other.tmp'
        unrelated.write_bytes(b'other task')
        before = self.snapshot()
        original = tempfile.NamedTemporaryFile

        @contextlib.contextmanager
        def broken_write(*args, **kwargs):
            with original(*args, **kwargs) as stream:
                class Broken:
                    name = stream.name
                    def write(self, data):
                        stream.write(data[:5])
                        raise OSError('partial write failed')
                yield Broken()

        for target, attribute, failure in (
            (cli_output.tempfile, 'NamedTemporaryFile', broken_write),
            (cli_output.os, 'replace', OSError('replace failed')),
            (cli_output.os, 'fsync', OSError('sync failed'))):
            with self.subTest(stage=attribute), mock.patch.object(target, attribute, side_effect=failure):
                status, stdout, _ = self.call_main(png2tex, self.png, output, '--fmt', 'rgba')
            self.assertEqual((status, stdout), (1, ''))
            self.assertEqual(self.snapshot(), before)

    def test_fev_second_replace_failure_reports_partial_update_and_preserves_remaining_file(self):
        first, second = self.root / 'result.json', self.root / 'result.fdp'
        first.write_bytes(b'old json')
        second.write_bytes(b'old fdp')
        original_replace = cli_output.os.replace
        def fail_second(source, destination):
            if Path(destination) == second:
                raise OSError('second replace failed')
            return original_replace(source, destination)
        with mock.patch.object(cli_output.os, 'replace', side_effect=fail_second):
            status, stdout, stderr = self.call_main(fev_extract, self.fev,
                '--json', first, '--fdp', second)
        self.assertEqual((status, stdout), (1, ''))
        self.assertIn('outputs already updated:', stderr)
        self.assertIn(str(first), stderr)
        self.assertEqual(json.loads(first.read_text())['project'], 'synthetic')
        self.assertEqual(second.read_bytes(), b'old fdp')
        self.assertEqual(self.fev.read_bytes(), fev_fixture())
        self.assertFalse(list(self.root.glob('.conversion-*.tmp')))


if __name__ == '__main__':
    unittest.main()
