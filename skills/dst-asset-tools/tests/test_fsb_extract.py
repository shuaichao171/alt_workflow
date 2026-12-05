"""FSB 提取路径安全：真实 CLI，仅使用独立构造的合成 PCM8 银行。"""
import contextlib
import importlib.util
import io
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

TOOL = Path(__file__).resolve().parents[1] / 'tools' / 'fsb_extract.py'
spec = importlib.util.spec_from_file_location('asset_fsb_extract', TOOL)
extractor = importlib.util.module_from_spec(spec)
spec.loader.exec_module(extractor)


def pcm_bank(names):
    """FSB5 v1：每流32字节，以满足数据偏移的32字节对齐。"""
    strings = bytearray()
    offsets = []
    for name in names:
        offsets.append(4 * len(names) + len(strings))
        strings += name.encode('utf-8') + b'\0'
    table = b''.join(struct.pack('<I', offset) for offset in offsets) + strings
    headers = b''.join(struct.pack('<Q', (32 << 34) | (index << 7) | (8 << 1))
                       for index in range(len(names)))
    audio = bytes(index % 256 for index in range(32 * len(names)))
    header = bytearray(60)
    header[:4] = b'FSB5'
    struct.pack_into('<IIIIII', header, 4, 1, len(names), len(headers), len(table), len(audio), 1)
    return bytes(header) + headers + table + audio


class FsbExtractTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.source = self.root / 'bank.fsb'
        self.output = self.root / 'out'

    def bank(self, *names):
        self.source.write_bytes(pcm_bank(names))

    def run_cli(self, *args, output=True):
        command = [sys.executable, '-B', str(TOOL), str(self.source)]
        if output:
            command.append(str(self.output))
        return subprocess.run(command + list(args), cwd=self.root, capture_output=True,
                              timeout=10, env=dict(os.environ, PYTHONDONTWRITEBYTECODE='1'))

    def assert_success(self, result):
        self.assertEqual(result.returncode, 0, result.stderr.decode('utf-8', 'replace'))

    def assert_failure(self, result):
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn(b'Traceback', result.stderr)

    def symlink(self, link, target, *, directory=False):
        try:
            link.symlink_to(target, target_is_directory=directory)
        except OSError:
            self.skipTest('Host does not allow symlinks')

    def test_legal_names_and_default_output(self):
        self.bank('bird song', '鸟鸣 (day)')
        self.assert_success(self.run_cli(output=False))
        output = self.source.with_suffix('')
        for index, filename in enumerate(('000_bird song.wav', '001_鸟鸣 (day).wav')):
            data = (output / filename).read_bytes()
            self.assertEqual(data[:4], b'RIFF')
            self.assertEqual(data[44:], bytes(range(index * 32, (index + 1) * 32)))

    def test_original_windows_escape_with_existing_first_directory(self):
        self.bank(r'folder\..\..\escaped')
        (self.output / '000_folder').mkdir(parents=True)
        sentinel = self.root / 'escaped.wav'
        sentinel.write_bytes(b'keep outside output')
        self.assert_success(self.run_cli())
        self.assertEqual(sentinel.read_bytes(), b'keep outside output')
        self.assertTrue((self.output / '000_folder_.._.._escaped.wav').is_file())
        self.assertEqual(list((self.output / '000_folder').iterdir()), [])

    def test_absolute_drive_paths_and_special_components_are_flattened(self):
        names = ('../../escaped', '/absolute/name', r'\absolute\name',
                 r'C:\outside\name', 'C:relative', r'\\server\share\name',
                 '.', '..', '', 'name:stream', 'bad?*<>|"\x01', 'trailing. ')
        self.bank(*names)
        self.assert_success(self.run_cli())
        files = list(self.output.iterdir())
        self.assertEqual(len(files), len(names))
        self.assertTrue(all(path.is_file() and path.resolve().parent == self.output.resolve()
                            for path in files))
        self.assertTrue(all(not any(char in path.name for char in '<>:"/\\|?*\x01')
                            for path in files))
        self.assertTrue((self.output / '006_stream.wav').is_file())
        self.assertTrue((self.output / '007_stream.wav').is_file())
        self.assertTrue((self.output / '008_stream.wav').is_file())
        self.assertTrue((self.output / '011_trailing.wav').is_file())
        self.assertFalse((self.root / 'escaped.wav').exists())

    def test_forward_slash_compatibility_and_duplicate_names(self):
        self.bank('bird/call', 'bird/call')
        self.assert_success(self.run_cli())
        self.assertEqual(sorted(path.name for path in self.output.iterdir()),
                         ['000_bird_call.wav', '001_bird_call.wav'])

    def test_repeated_export_refuses_overwrite(self):
        self.bank('sound')
        self.assert_success(self.run_cli())
        target = self.output / '000_sound.wav'
        target.write_bytes(b'user edited audio')
        self.assert_failure(self.run_cli())
        self.assertEqual(target.read_bytes(), b'user edited audio')

    def test_all_existing_targets_are_checked_before_writing(self):
        self.bank('first', 'second')
        self.output.mkdir()
        target = self.output / '001_second.wav'
        target.write_bytes(b'keep')
        self.assert_failure(self.run_cli())
        self.assertEqual(list(self.output.iterdir()), [target])
        self.assertEqual(target.read_bytes(), b'keep')

    def test_existing_directory_at_file_target_is_not_used(self):
        self.bank('sound')
        target = self.output / '000_sound.wav'
        target.mkdir(parents=True)
        self.assert_failure(self.run_cli())
        self.assertEqual(list(target.iterdir()), [])

    def test_output_file_symlink_is_rejected(self):
        self.bank('sound')
        self.output.mkdir()
        outside = self.root / 'keep.wav'
        outside.write_bytes(b'keep')
        target = self.output / '000_sound.wav'
        self.symlink(target, outside)
        self.assert_failure(self.run_cli())
        self.assertTrue(target.is_symlink())
        self.assertEqual(outside.read_bytes(), b'keep')

    def test_dangling_output_file_symlink_is_rejected(self):
        self.bank('sound')
        self.output.mkdir()
        outside = self.root / 'absent.wav'
        target = self.output / '000_sound.wav'
        self.symlink(target, outside)
        self.assert_failure(self.run_cli())
        self.assertTrue(target.is_symlink())
        self.assertFalse(outside.exists())

    def test_output_directory_symlink_is_rejected(self):
        self.bank('sound')
        outside = self.root / 'outside'
        outside.mkdir()
        self.symlink(self.output, outside, directory=True)
        self.assert_failure(self.run_cli())
        self.assertEqual(list(outside.iterdir()), [])

    def test_output_parent_symlink_is_rejected(self):
        self.bank('sound')
        outside = self.root / 'outside'
        outside.mkdir()
        link = self.root / 'linked-parent'
        self.symlink(link, outside, directory=True)
        self.output = link / 'new-output'
        self.assert_failure(self.run_cli())
        self.assertEqual(list(outside.iterdir()), [])

    @unittest.skipUnless(os.name == 'nt', 'Windows junction test')
    def test_windows_output_junction_is_rejected(self):
        self.bank('sound')
        outside = self.root / 'outside'
        outside.mkdir()
        result = subprocess.run(['cmd', '/d', '/c', 'mklink', '/J',
                                 str(self.output), str(outside)],
                                capture_output=True, timeout=10)
        if result.returncode:
            self.skipTest('Host does not allow directory junctions')
        try:
            self.assert_failure(self.run_cli())
            self.assertEqual(list(outside.iterdir()), [])
        finally:
            self.output.rmdir()  # 只删除本次创建的 junction 本身。

    def test_target_created_after_preflight_is_not_overwritten(self):
        self.bank('sound')
        target = self.output / '000_sound.wav'
        original_open = Path.open

        def race(path, mode='r', *args, **kwargs):
            if path == target and mode == 'xb':
                with original_open(target, 'wb') as stream:
                    stream.write(b'concurrent user file')
            return original_open(path, mode, *args, **kwargs)

        with patch.object(Path, 'open', race), contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            result = extractor.main([str(self.source), str(self.output)])
        self.assertEqual(result, 1)
        self.assertEqual(target.read_bytes(), b'concurrent user file')

    def test_list_does_not_create_output_even_for_unsafe_names(self):
        self.bank(r'folder\..\..\escaped')
        self.assert_success(self.run_cli('--list'))
        self.assertFalse(self.output.exists())


if __name__ == '__main__':
    unittest.main()
