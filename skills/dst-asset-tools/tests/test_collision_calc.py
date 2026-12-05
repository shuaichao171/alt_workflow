"""碰撞盒的帧区间、动画变体与原子保存；仅使用临时合成 BIN。"""
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / 'code'))
sys.path.insert(0, str(SKILL / 'tools'))
import anim_bin
import build_bin
import collision_calc

TOOL = SKILL / 'tools' / 'collision_calc.py'
SYMBOL = 123
ORIGINAL_BOX = (901, 902, 903, 904)


def make_build(specs):
    """每项是 (num, duration, (x0,y0,x1,y1))，刻意不按 num 排序。"""
    build = build_bin.Build()
    build.name = 'synthetic'
    build.materials = ['atlas-0.tex']
    symbol = build_bin.Symbol(namehash=SYMBOL)
    for num, duration, box in specs:
        start = len(build.alphaverts)
        if box is not None:
            x0, y0, x1, y1 = box
            for x, y in ((x0, y0), (x1, y0), (x0, y1), (x1, y1)):
                build.alphaverts.append(struct.pack('<6f', x, y, 0, 0, 0, 0))
        symbol.frames.append(build_bin.Frame(num, duration, 0, 0, 0, 0,
                                             start, len(build.alphaverts) - start))
    build.symbols = [symbol]
    return build


def make_anim(name, bank, facing, frames):
    animation = anim_bin.Anim(name, facing=facing, root_hash=bank, frame_rate=24)
    for index, symbol_frame in enumerate(frames):
        frame = anim_bin.AnimFrame(*ORIGINAL_BOX)
        frame.events = [700 + index]
        if symbol_frame is not None:
            frame.elements = [anim_bin.Element(SYMBOL, symbol_frame, 456, z=1.5)]
        animation.frames.append(frame)
    return animation


class CollisionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.anim_path = self.root / 'anim.bin'
        self.build_path = self.root / 'build.bin'
        self.build = make_build([(10, 2, (100, 200, 120, 240)),
                                 (0, 4, (0, 0, 4, 8)),
                                 (5, 2, (20, 30, 26, 40))])
        self.anim = anim_bin.AnimBin()
        self.anim.hash_table = {SYMBOL: 'synthetic_symbol'}
        self.anim.anims = [make_anim('idle', 111, 1, [5, 6, 0, 3, 10, 11])]

    def write_inputs(self):
        self.anim_path.write_bytes(self.anim.to_bytes())
        self.build_path.write_bytes(self.build.to_bytes())
        return self.anim_path.read_bytes(), self.build_path.read_bytes()

    def cli(self, *options, fault=None):
        args = [str(self.anim_path), str(self.build_path), *options]
        if fault is None:
            command = [sys.executable, '-B', str(TOOL), *args]
        else:
            # 仍执行真实 CLI；只在新子进程里注入合成 I/O 故障。
            inject = '''
import os, runpy, sys
from pathlib import Path
from unittest.mock import patch
tool, fault = sys.argv[1:3]
sys.argv = [tool, *sys.argv[3:]]
if fault == 'concurrent':
    real_fsync = os.fsync
    def effect(fd):
        real_fsync(fd)
        Path(sys.argv[1]).write_bytes(b'concurrent owner data')
    target = 'os.fsync'
else:
    target = 'os.' + fault
    effect = OSError('synthetic write failure')
with patch(target, side_effect=effect):
    runpy.run_path(tool, run_name='__main__')
'''
            command = [sys.executable, '-B', '-c', inject, str(TOOL), fault, *args]
        return subprocess.run(command, capture_output=True, text=True,
                              encoding='utf-8', errors='replace', check=False)

    def assert_no_temporary_files(self):
        self.assertEqual(sorted(path.name for path in self.root.iterdir()), ['anim.bin', 'build.bin'])

    def test_cli_duration_sparse_unordered_frames_and_preview_is_read_only(self):
        originals = self.write_inputs()
        result = self.cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = json.loads(result.stdout)
        self.assertEqual(rows, [{'index': 0, 'name': 'idle', 'root_hash': 111, 'facing': 1,
                                 'quads': [[23, 35, 6, 10], [23, 35, 6, 10],
                                           [2, 4, 4, 8], [2, 4, 4, 8],
                                           [110, 220, 20, 40], [110, 220, 20, 40]]}])
        self.assertEqual((self.anim_path.read_bytes(), self.build_path.read_bytes()), originals)
        self.assert_no_temporary_files()

    def test_cli_apply_keeps_all_same_name_variants_and_tail_frames(self):
        self.anim.anims = [make_anim('idle', 111, 1, [0, 5, 10]),
                           make_anim('idle', 111, 2, [5]),
                           make_anim('idle', 222, 1, [10, 0]),
                           make_anim('idle', 111, 1, [3, 11])]
        originals = self.write_inputs()
        preview = self.cli()
        self.assertEqual(preview.returncode, 0, preview.stderr)
        self.assertEqual([row['index'] for row in json.loads(preview.stdout)], [0, 1, 2, 3])
        result = self.cli('--apply')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('applied 8 quads', result.stdout)
        parsed = anim_bin.AnimBin.parse(self.anim_path.read_bytes())
        expected = [[(2, 4, 4, 8), (23, 35, 6, 10), (110, 220, 20, 40)],
                    [(23, 35, 6, 10)], [(110, 220, 20, 40), (2, 4, 4, 8)],
                    [(2, 4, 4, 8), (110, 220, 20, 40)]]
        self.assertEqual([[(f.x, f.y, f.w, f.h) for f in a.frames] for a in parsed.anims], expected)
        # 除 bbox 外，bank/facing、事件、矩阵、帧数及尾部名称表逐字节不变。
        for animation in parsed.anims:
            for frame in animation.frames:
                frame.x, frame.y, frame.w, frame.h = ORIGINAL_BOX
        self.assertEqual(parsed.to_bytes(), originals[0])
        self.assertEqual(self.build_path.read_bytes(), originals[1])
        self.assert_no_temporary_files()

    def test_affine_transforms_and_multiple_elements_union(self):
        self.anim.anims = [make_anim('union', 111, 1, [0])]
        frame = self.anim.anims[0].frames[0]
        # 旋转+平移后顶点界 [2,20]..[10,24]；另一元素镜像后为 [-4,0]..[0,8]。
        frame.elements = [anim_bin.Element(SYMBOL, 0, 456, a=0, b=1, c=-1, d=0, tx=10, ty=20),
                          anim_bin.Element(SYMBOL, 0, 456, a=-1)]
        self.assertEqual(collision_calc.calc(self.anim, self.build)[0]['quads'], [(3, 12, 14, 24)])

    def test_anim_filter_is_literal_and_preserves_unselected_variants(self):
        self.anim.anims = [make_anim('walk', 111, 1, [0]),
                           make_anim('walk_up', 111, 2, [5]),
                           make_anim('walk_up', 222, 4, [10, 11])]
        self.write_inputs()
        preview = self.cli('--anim', 'walk_up')
        self.assertEqual(preview.returncode, 0, preview.stderr)
        self.assertEqual([row['index'] for row in json.loads(preview.stdout)], [1, 2])
        result = self.cli('--anim', 'walk_up', '--apply')
        self.assertEqual(result.returncode, 0, result.stderr)
        parsed = anim_bin.AnimBin.parse(self.anim_path.read_bytes())
        self.assertEqual((parsed.anims[0].frames[0].x, parsed.anims[0].frames[0].y,
                          parsed.anims[0].frames[0].w, parsed.anims[0].frames[0].h), ORIGINAL_BOX)
        self.assertEqual([f.x for a in parsed.anims[1:] for f in a.frames], [23, 110, 110])

    def test_missing_or_ambiguous_frame_fails_without_writing(self):
        for requested, specs, reason in (
            (4, [(0, 4, (0, 0, 4, 8)), (5, 2, (20, 30, 26, 40))], 'missing'),
            (12, [(10, 2, (0, 0, 4, 8))], 'missing'),
            (2, [(0, 4, (0, 0, 4, 8)), (2, 2, (20, 30, 26, 40))], 'ambiguous'),
            (0, [(0, 0, (0, 0, 4, 8))], 'missing'),
            (0, [], 'missing'),
        ):
            with self.subTest(requested=requested, reason=reason):
                self.build = make_build(specs)
                self.anim.anims = [make_anim('idle', 111, 1, [requested])]
                originals = self.write_inputs()
                for options in ((), ('--apply',)):
                    result = self.cli(*options)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(reason + ' build frame interval', result.stderr)
                self.assertEqual((self.anim_path.read_bytes(), self.build_path.read_bytes()), originals)
                self.assert_no_temporary_files()

    def test_missing_symbol_in_later_variant_does_not_partially_save(self):
        bad = make_anim('idle', 222, 2, [0])
        bad.frames[0].elements[0].symbol_hash = 999
        self.anim.anims.append(bad)
        original, _ = self.write_inputs()
        result = self.cli('--apply')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('missing build symbol', result.stderr)
        self.assertEqual(self.anim_path.read_bytes(), original)

    def test_empty_animation_elements_and_zero_vertices_preserve_boxes(self):
        self.build = make_build([(0, 1, None)])
        self.anim.anims = [make_anim('empty_frames', 111, 1, []),
                           make_anim('empty_elements', 111, 1, [None]),
                           make_anim('transparent', 111, 1, [0])]
        original, _ = self.write_inputs()
        result = self.cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([row['quads'] for row in json.loads(result.stdout)], [[], [None], [None]])
        result = self.cli('--apply', fault='fsync')
        self.assertEqual(result.returncode, 0, result.stderr)  # no-op 不重写文件。
        self.assertEqual(self.anim_path.read_bytes(), original)

    def test_invalid_arguments_or_missing_name_do_not_write(self):
        original, _ = self.write_inputs()
        for options in (('--apply', '--anim', 'absent'), ('--apply', '--anim'), ('--apply', '--unknown')):
            with self.subTest(options=options):
                result = self.cli(*options)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(self.anim_path.read_bytes(), original)
                self.assert_no_temporary_files()

    def test_truncated_inputs_do_not_write(self):
        originals = self.write_inputs()
        for target, content in ((self.anim_path, originals[0]), (self.build_path, originals[1])):
            with self.subTest(target=target.name):
                self.write_inputs()
                target.write_bytes(content[:17])
                before = self.anim_path.read_bytes(), self.build_path.read_bytes()
                result = self.cli('--apply')
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual((self.anim_path.read_bytes(), self.build_path.read_bytes()), before)

    def test_bbox_float32_overflow_does_not_write(self):
        self.build = make_build([(0, 1, (0, 0, 3e38, 1))])
        self.anim.anims = [make_anim('overflow', 111, 1, [0])]
        self.anim.anims[0].frames[0].elements[0].a = 3e38
        original, _ = self.write_inputs()
        result = self.cli('--apply')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.anim_path.read_bytes(), original)
        self.assert_no_temporary_files()

    def test_staging_and_replace_failure_preserve_input(self):
        originals = self.write_inputs()
        for fault in ('fsync', 'replace'):
            with self.subTest(fault=fault):
                result = self.cli('--apply', fault=fault)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('synthetic write failure', result.stderr)
                self.assertEqual((self.anim_path.read_bytes(), self.build_path.read_bytes()), originals)
                self.assert_no_temporary_files()

    def test_concurrent_file_change_is_not_overwritten(self):
        self.write_inputs()
        result = self.cli('--apply', fault='concurrent')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('changed while calculating', result.stderr)
        self.assertEqual(self.anim_path.read_bytes(), b'concurrent owner data')
        self.assert_no_temporary_files()


if __name__ == '__main__':
    unittest.main()
