"""动画编辑安全与联动：真实 CLI + 可注入 I/O 故障的保存测试。"""
import importlib.util
import os
import struct
import subprocess
import sys
import tempfile
import unittest
import warnings
import zipfile
from pathlib import Path
from unittest.mock import patch

from test_anim_bin import fixture as anim_fixture
from test_build_bin import fixture as build_fixture
from anim_bin import Anim, AnimBin
from build_bin import Build, Symbol
from klei_hash import klei_hash

TOOL = Path(__file__).resolve().parents[1] / 'tools' / 'anim_edit.py'
spec = importlib.util.spec_from_file_location('asset_anim_edit', TOOL)
editor = importlib.util.module_from_spec(spec)
spec.loader.exec_module(editor)


def run_tool(path, *args):
    return subprocess.run([sys.executable, str(TOOL), str(path), *args],
                          capture_output=True, timeout=10,
                          env=dict(os.environ, PYTHONDONTWRITEBYTECODE='1'))


def pair():
    ab = AnimBin.parse(anim_fixture([]))
    bd = Build.parse(build_fixture([]))
    old_hash = klei_hash('sprite')
    bd.symbols[0].namehash = old_hash
    bd.hash_table = {old_hash: 'sprite'}
    ab.anims[0].root_hash = old_hash
    ab.anims[0].frames[0].elements[0].symbol_hash = old_hash
    ab.hash_table = {old_hash: 'sprite'}
    return ab, bd


class AnimationSafetyTests(unittest.TestCase):
    def assert_success(self, result):
        self.assertEqual(result.returncode, 0, result.stderr.decode('utf-8', 'replace'))

    def assert_failure(self, result):
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn(b'Traceback', result.stderr)

    def test_literal_suffix_is_not_stripped(self):
        for name in ('walk_up', 'walk_90s', 'walk_11010000'):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as root:
                path = Path(root) / 'anim.bin'
                ab = AnimBin.parse(anim_fixture([]))
                ab.anims[0].name = name
                path.write_bytes(ab.to_bytes())
                self.assert_success(run_tool(path, '--rename-anim', name, 'new_up'))
                result = AnimBin.parse(path.read_bytes()).anims[0]
                self.assertEqual((result.name, result.facing), ('new_up', 5))

    def test_literal_suffix_is_not_matched_by_base_name(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'anim.bin'
            ab = AnimBin.parse(anim_fixture())
            ab.anims[0].name = 'walk_up'
            data = ab.to_bytes()
            path.write_bytes(data)
            self.assert_failure(run_tool(path, '--rename-anim', 'walk', 'other'))
            self.assertEqual(path.read_bytes(), data)

    def test_multiple_facings_are_preserved_on_rename(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'anim.bin'
            ab = AnimBin()
            ab.anims = [Anim('idle', facing=value, root_hash=1) for value in (5, 48, 208)]
            path.write_bytes(ab.to_bytes())
            self.assert_success(run_tool(path, '--rename-anim', 'idle', 'walk'))
            output = AnimBin.parse(path.read_bytes())
            self.assertEqual([(a.name, a.facing) for a in output.anims],
                             [('walk', 5), ('walk', 48), ('walk', 208)])

    def test_variant_merge_is_rejected(self):
        cases = [([Anim('idle', 5), Anim('walk', 5)], ['--rename-anim', 'idle', 'walk']),
                 ([Anim('idle', 5), Anim('idle', 48)], ['--set-facing', 'idle', '255'])]
        for anims, args in cases:
            with self.subTest(args=args), tempfile.TemporaryDirectory() as root:
                path = Path(root) / 'anim.bin'
                ab = AnimBin()
                ab.anims = anims
                data = ab.to_bytes()
                path.write_bytes(data)
                self.assert_failure(run_tool(path, *args))
                self.assertEqual(path.read_bytes(), data)

    def test_invalid_operation_never_saves_partial_edit(self):
        cases = [('--framerate', 'nan'), ('--framerate', 'inf'), ('--framerate', '0'),
                 ('--framerate', '-1'), ('--framerate', '1e100'), ('--framerate', '1e-100'),
                 ('--set-facing', 'walk', '256'), ('--set-facing', 'walk', '-1'),
                 ('--set-facing', 'walk', 'not-an-int'), ('--rename-anim', 'absent', 'new'),
                 ('--rename-anim', 'walk', ''), ('--rename-anim', 'walk'),
                 ('--rename-symbol', 'sprite', 'new'), ('--unknown',), ('--list',)]
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'anim.bin'
            original = anim_fixture([])
            for args in cases:
                with self.subTest(args=args):
                    path.write_bytes(original)
                    self.assert_failure(run_tool(path, '--rename-anim', 'idle', 'walk', *args))
                    self.assertEqual(path.read_bytes(), original)
                    self.assertFalse(list(Path(root).glob('.anim-edit-*')))

    def test_decimal_facing_with_leading_zero(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'anim.bin'
            path.write_bytes(anim_fixture())
            self.assert_success(run_tool(path, '--set-facing', 'idle', '048'))
            self.assertEqual(AnimBin.parse(path.read_bytes()).anims[0].facing, 48)

    def test_symbol_rename_updates_root_elements_and_both_tables(self):
        for zipped in (False, True):
            with self.subTest(zipped=zipped), tempfile.TemporaryDirectory() as root:
                ab, bd = pair()
                path = Path(root) / ('animation.zip' if zipped else 'build.bin')
                members = {'anim.bin': ab.to_bytes(), 'build.bin': bd.to_bytes()}
                if zipped:
                    with zipfile.ZipFile(path, 'w') as archive:
                        for name, payload in members.items():
                            archive.writestr(name, payload)
                else:
                    for name, payload in members.items():
                        (path.parent / name).write_bytes(payload)
                self.assert_success(run_tool(path, '--rename-symbol', 'sprite', 'renamed',
                                             '--rename-symbol', 'renamed', 'final'))
                if zipped:
                    with zipfile.ZipFile(path) as archive:
                        a = AnimBin.parse(archive.read('anim.bin'))
                        b = Build.parse(archive.read('build.bin'))
                else:
                    a = AnimBin.parse(path.with_name('anim.bin').read_bytes())
                    b = Build.parse(path.read_bytes())
                h = klei_hash('final')
                self.assertEqual(a.anims[0].root_hash, h)
                self.assertEqual(a.anims[0].frames[0].elements[0].symbol_hash, h)
                self.assertEqual(b.symbols[0].namehash, h)
                self.assertEqual(a.hash_table, {h: 'final'})
                self.assertEqual(b.hash_table, {h: 'final'})

    def test_symbol_rename_without_elements_still_saves_anim_table(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'build.bin'
            ab, bd = pair()
            ab.anims[0].frames[0].elements.clear()
            ab.anims[0].root_hash = 123
            path.write_bytes(bd.to_bytes())
            path.with_name('anim.bin').write_bytes(ab.to_bytes())
            self.assert_success(run_tool(path, '--rename-symbol', 'sprite', 'new'))
            result = AnimBin.parse(path.with_name('anim.bin').read_bytes())
            self.assertEqual(result.hash_table, {klei_hash('new'): 'new'})

    def test_symbol_rename_works_without_name_tables(self):
        ab, bd = pair()
        ab.hash_table.clear()
        bd.hash_table.clear()
        messages = editor.edit(ab, bd, [('--rename-symbol', ['sprite', 'new'])])
        self.assertEqual(len(messages), 1)
        self.assertEqual(ab.anims[0].root_hash, klei_hash('new'))
        self.assertEqual(bd.symbols[0].namehash, klei_hash('new'))
        self.assertEqual(bd.hash_table, {})

    def test_symbol_collision_never_modifies_pair(self):
        for collision in ('symbol', 'build-table', 'anim-table'):
            with self.subTest(collision=collision), tempfile.TemporaryDirectory() as root:
                ab, bd = pair()
                h = klei_hash('taken')
                if collision == 'symbol':
                    bd.symbols.append(Symbol(name='taken'))
                elif collision == 'build-table':
                    bd.hash_table[h] = 'taken'
                else:
                    ab.hash_table[h] = 'taken'
                path = Path(root) / 'build.bin'
                originals = {'build.bin': bd.to_bytes(), 'anim.bin': ab.to_bytes()}
                for name, payload in originals.items():
                    (path.parent / name).write_bytes(payload)
                self.assert_failure(run_tool(path, '--rename-symbol', 'sprite', 'taken'))
                for name, payload in originals.items():
                    self.assertEqual((path.parent / name).read_bytes(), payload)

    def test_zip_metadata_is_preserved(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'animation.zip'
            entry = zipfile.ZipInfo('extra/data.txt', date_time=(2020, 3, 4, 5, 6, 8))
            entry.compress_type = zipfile.ZIP_STORED
            entry.comment = b'entry comment'
            entry.extra = struct.pack('<HH', 0x1234, 0)
            entry.external_attr = 0o100644 << 16
            with zipfile.ZipFile(path, 'w') as archive:
                archive.comment = b'archive comment'
                archive.writestr('anim.bin', anim_fixture([]))
                archive.writestr(entry, b'keep me')
            self.assert_success(run_tool(path, '--framerate', '60'))
            with zipfile.ZipFile(path) as archive:
                output = archive.getinfo(entry.filename)
                self.assertEqual(archive.comment, b'archive comment')
                self.assertEqual(archive.read(entry.filename), b'keep me')
                for field in ('date_time', 'compress_type', 'comment', 'extra', 'external_attr'):
                    self.assertEqual(getattr(output, field), getattr(entry, field))

    def test_duplicate_zip_member_is_rejected(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'animation.zip'
            with warnings.catch_warnings():
                warnings.simplefilter('ignore', UserWarning)
                with zipfile.ZipFile(path, 'w') as archive:
                    archive.writestr('anim.bin', anim_fixture())
                    archive.writestr('anim.bin', anim_fixture([]))
            original = path.read_bytes()
            result = run_tool(path, '--framerate', '60')
            self.assert_failure(result)
            self.assertIn(b'Duplicate ZIP member', result.stderr)
            self.assertEqual(path.read_bytes(), original)

    def test_list_does_not_save(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'anim.bin'
            path.write_bytes(anim_fixture([]))
            original, mtime = path.read_bytes(), path.stat().st_mtime_ns
            self.assert_success(run_tool(path, '--list'))
            self.assertEqual((path.read_bytes(), path.stat().st_mtime_ns), (original, mtime))

    def test_missing_bin_and_missing_operation_are_errors(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'empty.zip'
            with zipfile.ZipFile(path, 'w') as archive:
                archive.writestr('readme.txt', b'no bins')
            original = path.read_bytes()
            self.assert_failure(run_tool(path, '--list'))
            self.assert_failure(run_tool(path))
            self.assertEqual(path.read_bytes(), original)


    def test_build_only_rename_keeps_vertex_payload_and_empty_table(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'build.bin'
            original = build_fixture([])
            path.write_bytes(original)
            self.assert_success(run_tool(path, '--rename-build', 'new_build'))
            parsed = Build.parse(path.read_bytes())
            self.assertEqual(parsed.name, 'new_build')
            self.assertEqual(parsed.alphaverts, Build.parse(original).alphaverts)
            self.assertTrue(parsed.hashtab_present)

    def test_malformed_build_does_not_save_valid_anim(self):
        with tempfile.TemporaryDirectory() as root:
            a, b = Path(root) / 'anim.bin', Path(root) / 'build.bin'
            a.write_bytes(anim_fixture([]))
            b.write_bytes(build_fixture()[:-1])
            originals = (a.read_bytes(), b.read_bytes())
            self.assert_failure(run_tool(a, '--framerate', '60'))
            self.assertEqual((a.read_bytes(), b.read_bytes()), originals)

    def test_noop_zip_keeps_whole_archive_bytes_and_timestamp(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'animation.zip'
            with zipfile.ZipFile(path, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
                archive.writestr('anim.bin', anim_fixture([]))
            original, mtime = path.read_bytes(), path.stat().st_mtime_ns
            self.assert_success(run_tool(path, '--framerate', '24'))
            self.assertEqual((path.read_bytes(), path.stat().st_mtime_ns), (original, mtime))


class SaveFailureTests(unittest.TestCase):
    def test_replace_failure_rolls_back_pair(self):
        with tempfile.TemporaryDirectory() as root:
            a, b = Path(root) / 'anim.bin', Path(root) / 'build.bin'
            a.write_bytes(b'old anim')
            b.write_bytes(b'old build')
            replace, calls = os.replace, []

            def fail_second(source, target):
                calls.append(target)
                if len(calls) == 2:
                    raise OSError('injected failure')
                return replace(source, target)

            with patch.object(editor.os, 'replace', side_effect=fail_second):
                with self.assertRaisesRegex(OSError, 'injected'):
                    editor.replace_files({a: b'new anim', b: b'new build'})
            self.assertEqual(a.read_bytes(), b'old anim')
            self.assertEqual(b.read_bytes(), b'old build')
            self.assertFalse(list(Path(root).glob('.anim-edit-*')))

    def test_staging_failure_leaves_pair_unchanged(self):
        with tempfile.TemporaryDirectory() as root:
            a, b = Path(root) / 'anim.bin', Path(root) / 'build.bin'
            a.write_bytes(b'old anim')
            b.write_bytes(b'old build')
            with patch.object(editor.os, 'fsync', side_effect=OSError('disk failure')):
                with self.assertRaises(OSError):
                    editor.replace_files({a: b'new anim', b: b'new build'})
            self.assertEqual(a.read_bytes(), b'old anim')
            self.assertEqual(b.read_bytes(), b'old build')
            self.assertFalse(list(Path(root).glob('.anim-edit-*')))


    def test_edit_since_loading_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as root:
            a = Path(root) / 'anim.bin'
            a.write_bytes(b'user edit')
            with self.assertRaisesRegex(ValueError, 'since loading'):
                editor.replace_files({a: b'new anim'}, {a: b'original anim'})
            self.assertEqual(a.read_bytes(), b'user edit')
            self.assertFalse(list(Path(root).glob('.anim-edit-*')))

    def test_input_changed_during_staging_is_preserved(self):
        with tempfile.TemporaryDirectory() as root:
            a = Path(root) / 'anim.bin'
            a.write_bytes(b'old anim')
            sync, calls = os.fsync, []

            def change_input(fd):
                sync(fd)
                calls.append(fd)
                if len(calls) == 1:
                    a.write_bytes(b'user edit')

            with patch.object(editor.os, 'fsync', side_effect=change_input):
                with self.assertRaisesRegex(ValueError, 'during save'):
                    editor.replace_files({a: b'new anim'})
            self.assertEqual(a.read_bytes(), b'user edit')
            self.assertFalse(list(Path(root).glob('.anim-edit-*')))

    def test_rollback_failure_keeps_original_backup(self):
        with tempfile.TemporaryDirectory() as root:
            a, b = Path(root) / 'anim.bin', Path(root) / 'build.bin'
            a.write_bytes(b'old anim')
            b.write_bytes(b'old build')
            replace, calls = os.replace, []

            def fail_replace_and_rollback(source, target):
                calls.append(target)
                if len(calls) >= 2:
                    raise OSError('injected failure')
                return replace(source, target)

            with patch.object(editor.os, 'replace', side_effect=fail_replace_and_rollback):
                with self.assertRaisesRegex(OSError, 'Rollback failed'):
                    editor.replace_files({a: b'new anim', b: b'new build'})
            backups = list(Path(root).glob('.anim-edit-*'))
            self.assertEqual(len(backups), 1)
            self.assertEqual(backups[0].read_bytes(), b'old anim')
            self.assertEqual(b.read_bytes(), b'old build')


if __name__ == '__main__':
    unittest.main()
