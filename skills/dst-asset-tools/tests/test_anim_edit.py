"""真实 CLI 回归：无操作改写、有效编辑与失败不覆盖输入。"""
import os
import struct
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from test_anim_bin import fixture
from anim_bin import AnimBin

TOOL = Path(__file__).resolve().parents[1] / 'tools' / 'anim_edit.py'


class AnimEditTests(unittest.TestCase):
    def run_tool(self, target, *args):
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1')
        return subprocess.run([sys.executable, str(TOOL), str(target), *args],
                              capture_output=True, env=env, timeout=10)

    def assert_success(self, result):
        self.assertEqual(result.returncode, 0, result.stderr.decode('utf-8', 'replace'))

    def test_bin_noop_preserves_all_table_forms(self):
        with tempfile.TemporaryDirectory() as root:
            target = Path(root) / 'anim.bin'
            for table in (None, [], [(789, 'sprite'), (123, 'bank')]):
                with self.subTest(table=table):
                    data = fixture(table)
                    target.write_bytes(data)
                    self.assert_success(self.run_tool(target, '--rename-anim', 'idle', 'idle'))
                    self.assertEqual(target.read_bytes(), data)

    def test_zip_noop_preserves_member_payloads(self):
        with tempfile.TemporaryDirectory() as root:
            target = Path(root) / 'animation.zip'
            for table in (None, [], [(789, 'sprite')]):
                with self.subTest(table=table):
                    members = {'anim.bin': fixture(table), 'atlas-0.tex': b'unmodified texture',
                               'extra/data.txt': b'unmodified metadata'}
                    with zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED) as archive:
                        for name, payload in members.items():
                            archive.writestr(name, payload)
                    self.assert_success(self.run_tool(target, '--framerate', '24'))
                    with zipfile.ZipFile(target) as archive:
                        self.assertEqual({name: archive.read(name) for name in archive.namelist()},
                                         members)

    def test_real_edit_keeps_other_animation_data_and_empty_table(self):
        with tempfile.TemporaryDirectory() as root:
            target = Path(root) / 'anim.bin'
            target.write_bytes(fixture([]))
            self.assert_success(self.run_tool(target, '--rename-anim', 'idle', 'walk',
                                             '--framerate', '60', '--set-facing', 'walk', '0x30'))
            data = target.read_bytes()
            parsed = AnimBin.parse(data)
            anim = parsed.anims[0]
            self.assertEqual((anim.name, anim.facing, anim.frame_rate), ('walk', 48, 60))
            self.assertEqual(anim.frames[0].events, [456, 456])
            self.assertEqual(anim.frames[0].elements[0].frame, 99)
            self.assertEqual(anim.frames[0].elements[0].tx, 10)
            self.assertTrue(parsed.hashtab_present)
            self.assertEqual(data[-4:], bytes(4))
            self.assertEqual(parsed.to_bytes(), data)

    def test_invalid_input_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as root:
            data = bytearray(fixture([]))
            struct.pack_into('<I', data, 4, 999)
            for zipped in (False, True):
                with self.subTest(zipped=zipped):
                    target = Path(root) / ('animation.zip' if zipped else 'anim.bin')
                    if zipped:
                        with zipfile.ZipFile(target, 'w') as archive:
                            archive.writestr('anim.bin', data)
                    else:
                        target.write_bytes(data)
                    original = target.read_bytes()
                    result = self.run_tool(target, '--rename-anim', 'idle', 'walk')
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(b'unsupported ANIM version', result.stderr)
                    self.assertEqual(target.read_bytes(), original)


if __name__ == '__main__':
    unittest.main()
