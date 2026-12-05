"""Resource-name CLI: independently constructed PO text and ZIP entries."""
import json
import contextlib
import importlib.util
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import zipfile

TOOL = Path(__file__).resolve().parents[1] / 'tools' / 'search_names.py'
SPEC = importlib.util.spec_from_file_location('search_names_under_test', TOOL)
search_names = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(search_names)


class SearchNamesTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def run_cli(self, *args):
        return subprocess.run([sys.executable, '-B', str(TOOL), *map(str, args)],
                              capture_output=True, timeout=10, cwd=self.root)

    def make_po(self, name='source.po'):
        src = self.root / name
        src.write_text('msgctxt "STRINGS.NAMES.TORCH"\nmsgid "Torch"\nmsgstr "火把"\n',
                       encoding='utf-8')
        return src

    def call_main(self, src, out):
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            status = search_names.main([str(src), str(out)])
        return status, stdout.getvalue(), stderr.getvalue()

    def assert_refused_unchanged(self, src, out):
        original = src.read_bytes()
        result = self.run_cli(src, out)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, b'')
        self.assertIn(b'output must not refer to the input', result.stderr)
        self.assertEqual(src.read_bytes(), original)

    def test_same_input_output_po_and_zip_are_refused(self):
        src = self.make_po()
        self.assert_refused_unchanged(src, src)
        src = self.root / 'source.zip'
        with zipfile.ZipFile(src, 'w') as archive:
            archive.writestr('one.lua', 'prefab="torch"')
        self.assert_refused_unchanged(src, src)

    def test_normalized_relative_and_case_aliases_are_refused(self):
        src = self.make_po()
        (self.root / 'sub').mkdir()
        for out in ('./source.po', 'sub/../source.po'):
            with self.subTest(out=out):
                self.assert_refused_unchanged(src, out)
        if os.name == 'nt':
            self.assert_refused_unchanged(src, 'SOURCE.PO')

    def test_hardlink_to_input_is_refused(self):
        src, out = self.make_po(), self.root / 'alias.json'
        try:
            os.link(src, out)
        except OSError:
            self.skipTest('Filesystem hardlinks unavailable')
        self.assert_refused_unchanged(src, out)
        self.assertTrue(src.samefile(out))

    def test_symlink_to_input_is_refused(self):
        src, out = self.make_po(), self.root / 'alias.json'
        try:
            out.symlink_to(src)
        except OSError:
            self.skipTest('File symlink permission unavailable')
        self.assert_refused_unchanged(src, out)
        self.assertTrue(out.is_symlink())

    @unittest.skipUnless(os.name == 'nt', 'Windows junction semantics')
    def test_junction_alias_refused_but_distinct_output_allowed(self):
        real = self.root / 'real'
        real.mkdir()
        src = self.make_po('real/source.po')
        alias = self.root / 'junction'
        environment = dict(os.environ, NAMES_TEST_ALIAS=str(alias), NAMES_TEST_TARGET=str(real))
        created = subprocess.run([
            'powershell.exe', '-NoProfile', '-Command',
            'New-Item -ItemType Junction -Path $env:NAMES_TEST_ALIAS '
            '-Target $env:NAMES_TEST_TARGET -ErrorAction Stop | Out-Null'],
            env=environment, capture_output=True, timeout=15)
        if created.returncode:
            self.skipTest('Windows directory junction unavailable')
        self.addCleanup(alias.rmdir)  # Remove only the synthetic junction entry, never its target.
        self.assert_refused_unchanged(src, alias / 'source.po')
        result = self.run_cli(src, alias / 'result.json')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads((real / 'result.json').read_text(encoding='utf-8')),
                         [['TORCH', '火把']])

    def test_existing_output_updates_without_modifying_other_hardlink(self):
        src = self.make_po()
        original = src.read_bytes()
        out, other = self.root / 'result.json', self.root / 'previous.json'
        out.write_bytes(b'previous result')
        try:
            os.link(out, other)
        except OSError:
            self.skipTest('Filesystem hardlinks unavailable')
        result = self.run_cli(src, out)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(out.read_text(encoding='utf-8')), [['TORCH', '火把']])
        self.assertEqual(other.read_bytes(), b'previous result')
        self.assertEqual(src.read_bytes(), original)
        self.assertFalse(list(self.root.glob('.search_names-*.tmp')))

    def test_independent_output_symlink_is_replaced_not_followed(self):
        src = self.make_po()
        other, out = self.root / 'previous.json', self.root / 'result.json'
        other.write_bytes(b'previous result')
        try:
            out.symlink_to(other)
        except OSError:
            self.skipTest('File symlink permission unavailable')
        result = self.run_cli(src, out)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(out.is_symlink())
        self.assertEqual(json.loads(out.read_text(encoding='utf-8')), [['TORCH', '火把']])
        self.assertEqual(other.read_bytes(), b'previous result')

    def test_scan_and_serialization_errors_preserve_input_and_old_output(self):
        src, out = self.make_po(), self.root / 'keep.json'
        out.write_bytes(b'keep')
        original = src.read_bytes()
        before = set(self.root.iterdir())
        for target, attribute, failure in (
                (search_names.search_index, 'scan_po', OSError('synthetic read failure')),
                (search_names.json, 'dumps', TypeError('synthetic serialization failure'))):
            with self.subTest(stage=attribute), mock.patch.object(target, attribute, side_effect=failure):
                status, stdout, stderr = self.call_main(src, out)
            self.assertEqual(status, 1)
            self.assertEqual(stdout, '')
            self.assertIn('search_names:', stderr)
            self.assertEqual(src.read_bytes(), original)
            self.assertEqual(out.read_bytes(), b'keep')
            self.assertEqual(set(self.root.iterdir()), before)

    def test_write_flush_sync_and_replace_failures_preserve_files_and_clean_only_own_temp(self):
        src, out = self.make_po(), self.root / 'keep.json'
        original = src.read_bytes()
        unrelated = self.root / '.search_names-preexisting.tmp'
        unrelated.write_bytes(b'other task')
        original_tempfile = tempfile.NamedTemporaryFile

        @contextlib.contextmanager
        def failing_tempfile(stage, *args, **kwargs):
            with original_tempfile(*args, **kwargs) as stream:
                class FailingStream:
                    name = stream.name

                    def write(self, data):
                        if stage == 'write':
                            stream.write(data[:5])
                            raise OSError('synthetic partial write failure')
                        return stream.write(data)

                    def flush(self):
                        if stage == 'flush':
                            raise OSError('synthetic flush failure')
                        return stream.flush()

                    def fileno(self):
                        return stream.fileno()
                yield FailingStream()

        for present in (False, True):
            for stage in ('write', 'flush', 'fsync', 'replace'):
                with self.subTest(existing_output=present, stage=stage):
                    if present:
                        out.write_bytes(b'keep')
                    else:
                        out.unlink(missing_ok=True)
                    before = set(self.root.iterdir())
                    if stage in ('write', 'flush'):
                        patcher = mock.patch.object(search_names.tempfile, 'NamedTemporaryFile',
                            side_effect=lambda *a, **kw: failing_tempfile(stage, *a, **kw))
                    else:
                        patcher = mock.patch.object(search_names.os, stage,
                            side_effect=OSError('synthetic ' + stage + ' failure'))
                    with patcher:
                        status, stdout, stderr = self.call_main(src, out)
                    self.assertEqual(status, 1)
                    self.assertEqual(stdout, '')
                    self.assertIn('search_names:', stderr)
                    self.assertEqual(src.read_bytes(), original)
                    self.assertEqual(set(self.root.iterdir()), before)
                    self.assertEqual(unrelated.read_bytes(), b'other task')
                    if present:
                        self.assertEqual(out.read_bytes(), b'keep')
                    else:
                        self.assertFalse(out.exists())

    def test_input_hardlink_created_after_scan_is_refused_before_replace(self):
        src, out = self.make_po(), self.root / 'new.json'
        original = src.read_bytes()
        scan = search_names.search_index.scan_po

        def scan_then_link(path):
            result = scan(path)
            os.link(src, out)
            return result

        with mock.patch.object(search_names.search_index, 'scan_po', side_effect=scan_then_link):
            status, stdout, stderr = self.call_main(src, out)
        self.assertEqual(status, 1)
        self.assertEqual(stdout, '')
        self.assertIn('output must not refer to the input', stderr)
        self.assertEqual(src.read_bytes(), original)
        self.assertTrue(out.samefile(src))
        self.assertFalse(list(self.root.glob('.search_names-*.tmp')))

    def test_po_default_output_preserves_pairs_order_unicode_and_duplicates(self):
        src = self.root / 'names.po'
        pairs = [('TORCH', '火把'), ('AXE', '斧头'), ('TORCH', '另一火把')]
        src.write_text('\n\n'.join(f'msgctxt "STRINGS.NAMES.{key}"\n'
                                  f'msgid "Original"\nmsgstr "{value}"'
                                  for key, value in pairs), encoding='utf-8')
        result = self.run_cli(src)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(src.with_suffix('.names.json').read_text(encoding='utf-8')),
                         [list(pair) for pair in pairs])
        self.assertIn(b'names: 3', result.stdout)

    def test_empty_po_and_explicit_output(self):
        src, out = self.root / 'empty.PO', self.root / 'chosen.json'
        src.write_text('# no STRINGS.NAMES entries\n', encoding='utf-8')
        result = self.run_cli(src, out)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(out.read_text(encoding='utf-8')), [])

    def test_zip_model_and_sorted_unique_names_remain_unchanged(self):
        src = self.root / 'scripts.ZIP'
        with zipfile.ZipFile(src, 'w') as archive:
            archive.writestr('scripts/one.lua', 'prefab="z"\nprefab="a"\nbuild="body"\nbank="idle"')
            archive.writestr('scripts/two.lua', 'prefab="a"\nCreatePrefabSkin("skin")\nbase_prefab="base"')
            archive.writestr('not-lua.txt', 'prefab="ignored"')
        result = self.run_cli(src)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(src.with_suffix('.names.json').read_text(encoding='utf-8')),
                         # Existing regex also sees the suffix in base_prefab; keep its model.
                         {'prefab': ['a', 'base', 'z'], 'build': ['body'], 'bank': ['idle'],
                          'skin': ['skin'], 'base_prefab': ['base']})

    def test_invalid_cli_and_input_leave_existing_output_unchanged(self):
        out = self.root / 'keep.json'
        out.write_bytes(b'keep')
        invalid = self.root / 'notzip.zip'
        invalid.write_bytes(b'not a zip')
        unsupported = self.root / 'source.lua'
        unsupported.write_text('prefab="a"', encoding='utf-8')
        for args in ((), (self.root / 'missing.po', out), (invalid, out),
                     (unsupported, out), (unsupported, out, '--unknown')):
            with self.subTest(args=args):
                result = self.run_cli(*args)
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn(b'Traceback', result.stderr)
                self.assertEqual(out.read_bytes(), b'keep')


if __name__ == '__main__':
    unittest.main()
