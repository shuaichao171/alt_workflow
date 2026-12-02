"""SCML 编译端到端：语义往返、旧工程采样、几何/图集与发布安全。"""
import copy
import json
import math
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from unittest.mock import patch

from test_anim_decompile import fixtures, package
from anim_bin import AnimBin
from build_bin import Build, Frame
from anim_decompile import decompile_zip_to_directory, read_archive
import anim_compile as compiler
from anim_compile import compile_scml, compile_scml_to_zip
from pngio import write_png, read_png
from klei_hash import klei_hash
from scml_atlas import split_edges, image_regions, pack_atlas
from ktex import KTex

TOOL = Path(__file__).resolve().parents[1] / 'tools' / 'compile_anim.py'


def compare_anim(test, before, after):
    a, b = AnimBin.parse(before).anims, AnimBin.parse(after).anims
    test.assertEqual(len(a), len(b))
    for x, y in zip(a, b):
        test.assertEqual((x.name, x.facing, x.root_hash, x.frame_rate, len(x.frames)),
                         (y.name, y.facing, y.root_hash, y.frame_rate, len(y.frames)))
        for f, g in zip(x.frames, y.frames):
            test.assertEqual(f.events, g.events)
            test.assertEqual(len(f.elements), len(g.elements))
            for i, j in zip(sorted(f.elements, key=lambda e: -e.z), sorted(g.elements, key=lambda e: -e.z)):
                test.assertEqual((i.symbol_hash, i.layer_hash, i.frame, i.z),
                                 (j.symbol_hash, j.layer_hash, j.frame, j.z))
                for key in ('a', 'b', 'c', 'd', 'tx', 'ty'):
                    test.assertAlmostEqual(getattr(i, key), getattr(j, key), places=5)


class CompileTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.build, self.anim, self.tex, _ = fixtures()
        self.source = self.root / 'source.zip'
        self.project()

    def project(self):
        self.source = package(self.root / f'input-{len(list(self.root.iterdir()))}.zip',
                              self.build, self.anim, {'atlas-0.tex': self.tex})
        self.out = self.root / f'project-{len(list(self.root.iterdir()))}'
        result = decompile_zip_to_directory(self.source, self.out)
        self.scml = result.scml_path
        return self.scml

    def edit_xml(self, change):
        tree = ET.parse(self.scml)
        change(tree.getroot())
        tree.write(self.scml, encoding='utf-8', xml_declaration=True)

    def test_roundtrip_animation_and_lossless_png(self):
        result = compile_scml_to_zip(self.scml, self.root / 'result.zip', texture_format='rgba')
        compare_anim(self, self.anim.to_bytes(), result.files['anim.bin'])
        back = decompile_zip_to_directory(self.root / 'result.zip', self.root / 'back')
        for file in self.out.rglob('*.png'):
            self.assertEqual(read_png(file), read_png(back.output_directory / file.relative_to(self.out)))
        self.assertEqual((result.pages, result.symbols, result.frames, result.anims), (1, 1, 1, 1))
        build = Build.parse(result.files['build.bin'])
        self.assertEqual([(f.num, f.duration) for f in build.symbols[0].frames], [(2, 3)])

    def test_four_fps_901_frames_sparse_ids_hashes_and_literal_names(self):
        self.build.hash_table.clear()
        self.anim.hash_table.clear()
        self.build.symbols[0].frames = [Frame(n, 1, 1, -1, 4, 4, 0, 6) for n in (2, 99)]
        template = self.anim.anims[0]
        self.anim.anims = []
        for fps in (24, 30, 60, 23.976):
            animation = copy.deepcopy(template)
            animation.name, animation.facing, animation.frame_rate = 'literal_up', 208, fps
            animation.root_hash += len(self.anim.anims)
            animation.frames = [copy.deepcopy(template.frames[i % 4]) for i in range(901)]
            for i, frame in enumerate(animation.frames):
                for element in frame.elements:
                    element.frame = 2 if i % 2 else 99
            self.anim.anims.append(animation)
        result = compile_scml(self.project(), texture_format='rgba')
        compare_anim(self, self.anim.to_bytes(), result.files['anim.bin'])
        build = Build.parse(result.files['build.bin'])
        self.assertEqual([(f.num, f.duration) for f in build.symbols[0].frames], [(2, 1), (99, 1)])

    def test_dxt5_default_mips_and_alpha_orientation(self):
        result = compile_scml(self.scml)
        tex = KTex.parse(result.files['atlas-0.tex'])
        self.assertEqual(tex.fmt, 2)
        self.assertEqual([(m[0], m[1]) for m in tex.mips], [(16, 16), (8, 8), (4, 4), (2, 2), (1, 1)])
        rgba = tex.decode_mip()
        # 上下、左右的颜色和 alpha 梯度应保持；DXT 是有损编码，不能要求 RGB 原字节。
        self.assertLess(rgba[(0 * 16 + 0) * 4 + 1], rgba[(3 * 16 + 0) * 4 + 1])
        self.assertGreater(rgba[3], rgba[2 * 4 + 3])
        self.assertEqual(compile_scml(self.scml, mips=False).pages, 1)

    def test_legacy_sampling_and_direction_layer_conventions(self):
        self.edit_xml(lambda root: [node.attrib.pop(key) for node in root.findall('entity/animation')
                                   for key in ('dst_fps', 'dst_frame_count', 'dst_name', 'dst_facing')])
        result = compile_scml(self.scml, texture_format='rgba')
        anim = AnimBin.parse(result.files['anim.bin']).anims[0]
        self.assertEqual((anim.name, anim.facing, anim.frame_rate, len(anim.frames)), ('idle', 5, 30, 6))

    def test_inconsistent_metadata_grid_and_hash_fail(self):
        original = self.scml.read_bytes()
        changes = [lambda r: r.find('entity/animation').set('length', '1'),
                   lambda r: r.find('entity/animation/mainline/key').set('time', '1'),
                   lambda r: r.find('folder').set('dst_hash', '-1'),
                   lambda r: r.find('entity/animation').set('dst_fps', '0'),
                   lambda r: r.find('entity/animation').attrib.pop('dst_frame_count')]
        for change in changes:
            self.scml.write_bytes(original)
            self.edit_xml(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                compile_scml(self.scml)

    def test_missing_image_and_unsafe_paths_never_publish(self):
        original = self.scml.read_bytes()
        for filename in ('absent.png', '../outside.png', '/absolute.png', 'C:/image.png'):
            self.scml.write_bytes(original)
            self.edit_xml(lambda r: r.find('folder/file').set('name', filename))
            target = self.root / 'failed.zip'
            with self.subTest(filename=filename), self.assertRaises((ValueError, OSError)):
                compile_scml_to_zip(self.scml, target)
            self.assertFalse(target.exists())
            self.assertFalse(list(self.root.glob('.anim-compile-*')))

    def test_output_is_new_and_deterministic(self):
        a, b = self.root / 'a.zip', self.root / 'b.zip'
        compile_scml_to_zip(self.scml, a, texture_format='rgba')
        compile_scml_to_zip(self.scml, b, texture_format='rgba')
        self.assertEqual(a.read_bytes(), b.read_bytes())
        before = a.read_bytes()
        with self.assertRaisesRegex(ValueError, 'already exists'):
            compile_scml_to_zip(self.scml, a)
        self.assertEqual(a.read_bytes(), before)

    def test_publish_race_and_staging_failure(self):
        dest = self.root / 'race.zip'
        compile_func = compiler.compile_scml
        def race(*args, **kwargs):
            result = compile_func(*args, **kwargs)
            dest.write_bytes(b'user data')
            return result
        with patch.object(compiler, 'compile_scml', side_effect=race):
            with self.assertRaises(FileExistsError):
                compile_scml_to_zip(self.scml, dest, texture_format='rgba')
        self.assertEqual(dest.read_bytes(), b'user data')
        dest.unlink()
        with patch.object(compiler.os, 'fsync', side_effect=OSError('disk failure')):
            with self.assertRaises(OSError):
                compile_scml_to_zip(self.scml, dest, texture_format='rgba')
        self.assertFalse(dest.exists())
        self.assertFalse(list(self.root.glob('.anim-compile-*')))

    def test_actual_png_dimensions_and_pivot_dedup(self):
        def edit(root):
            images = root.findall('folder/file')
            for image in images:
                image.set('width', '999')
                image.set('height', '777')
            images[1].set('pivot_x', '.5')
        self.edit_xml(edit)
        result = compile_scml(self.scml, texture_format='rgba')
        build = Build.parse(result.files['build.bin'])
        self.assertEqual([(f.num, f.duration, f.w, f.h) for f in build.symbols[0].frames],
                         [(2, 1, 4, 4), (3, 1, 4, 4), (4, 1, 4, 4)])

    def test_all_transparent_images_have_no_atlas_but_keep_frames(self):
        for file in self.out.rglob('*.png'):
            write_png(file, 4, 4, bytes(64))
        result = compile_scml(self.scml, texture_format='rgba')
        self.assertEqual(result.pages, 0)
        build = Build.parse(result.files['build.bin'])
        self.assertEqual((build.symbols[0].frames[0].av_count, build.materials), (0, []))
        self.assertEqual(len(AnimBin.parse(result.files['anim.bin']).anims[0].frames), 4)

    def test_build_only_engineering(self):
        self.edit_xml(lambda root: [root.remove(entity) for entity in root.findall('entity')])
        result = compile_scml(self.scml, texture_format='rgba')
        self.assertEqual(result.anims, 0)
        self.assertEqual(len(Build.parse(result.files['build.bin']).symbols), 1)

    def test_invalid_options_and_budgets(self):
        for kwargs in ({'size_limit': 20}, {'pad': 1}, {'texture_format': 'rgb'}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                compile_scml(self.scml, **kwargs)
        for key in ('MAX_IMAGES', 'MAX_TOTAL_PIXELS', 'MAX_OUTPUT', 'MAX_VERTICES'):
            with patch.object(compiler, key, 0), self.subTest(key=key), self.assertRaisesRegex(ValueError, 'budget'):
                compile_scml(self.scml, texture_format='rgba')

    def test_prefab_path_substitution_and_malformed_png(self):
        file = self.out / (self.scml.stem + '.png')
        write_png(file, 4, 4, bytes([80, 120, 160, 255] * 16))
        self.edit_xml(lambda root: [node.set('name', '%(prefab)s.png') for node in root.findall('folder/file')])
        self.assertEqual(compile_scml(self.scml, texture_format='rgba').frames, 1)
        file.write_bytes(b'broken PNG')
        with self.assertRaisesRegex(ValueError, 'PNG'):
            compile_scml_to_zip(self.scml, self.root / 'bad.zip')
        self.assertFalse((self.root / 'bad.zip').exists())

    def test_huge_pivot_and_transform_fail_before_publishing(self):
        original = self.scml.read_bytes()
        for selector, attr in (('folder/file', 'pivot_x'), ('.//timeline/key/bone', 'scale_x')):
            self.scml.write_bytes(original)
            self.edit_xml(lambda root: root.find(selector).set(attr, '1e100'))
            with self.subTest(attr=attr), self.assertRaises(ValueError):
                compile_scml_to_zip(self.scml, self.root / 'overflow.zip')
            self.assertFalse((self.root / 'overflow.zip').exists())

    def test_symlink_escape_is_rejected(self):
        outside = self.root / 'outside.png'
        write_png(outside, 1, 1, bytes(4))
        link = self.out / 'linked.png'
        try:
            link.symlink_to(outside)
        except OSError:
            self.skipTest('Host does not allow symlinks')
        self.edit_xml(lambda root: root.find('folder/file').set('name', link.name))
        with self.assertRaisesRegex(ValueError, 'escapes project'):
            compile_scml(self.scml)

    def test_unsupported_hardlink_does_not_publish_or_leak_stage(self):
        with patch.object(compiler.os, 'link', side_effect=OSError('unsupported')):
            with self.assertRaises(OSError):
                compile_scml_to_zip(self.scml, self.root / 'failed.zip', texture_format='rgba')
        self.assertFalse((self.root / 'failed.zip').exists())
        self.assertFalse(list(self.root.glob('.anim-compile-*')))

    def test_region_trim_and_multipage_compile(self):
        # 三张图各占一个 16px 页；只左上递归块有内容，恢复时仍为 64x64 画布。
        for index, file in enumerate(self.out.rglob('*.png')):
            raw = bytearray(64 * 64 * 4)
            for y in range(16):
                for x in range(16):
                    raw[(y * 64 + x) * 4:(y * 64 + x) * 4 + 4] = bytes([index * 80, 40, 100, 255])
            write_png(file, 64, 64, raw)
        result = compile_scml_to_zip(self.scml, self.root / 'trimmed.zip', size_limit=32, texture_format='rgba')
        self.assertEqual(result.pages, 3)
        back = decompile_zip_to_directory(self.root / 'trimmed.zip', self.root / 'trimmed-back')
        for file in self.out.rglob('*.png'):
            self.assertEqual(read_png(file), read_png(back.output_directory / file.relative_to(self.out)))

    def test_cli_json_success_and_no_overwrite(self):
        dest = self.root / 'cli.zip'
        args = [sys.executable, str(TOOL), str(self.scml), str(dest), '--format', 'rgba', '--json']
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1')
        result = subprocess.run(args, capture_output=True, timeout=15, env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['animations'], 1)
        result = subprocess.run(args, capture_output=True, timeout=15, env=env)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn(b'Traceback', result.stderr)


class AtlasTests(unittest.TestCase):
    def test_recursive_edges(self):
        self.assertEqual(split_edges(141), [0, 17, 35, 52, 70, 87, 105, 123, 141])

    def test_region_order_opaque_then_partial(self):
        raw = bytes([255, 0, 0, 255] * 32 + [0, 255, 0, 128] * 32)
        self.assertEqual(image_regions(raw, 64, 1), [(0, 0, 32, 1), (32, 0, 32, 1)])
        self.assertEqual(image_regions(bytes(64), 4, 4), [])

    def test_multiple_pages_alignment_and_limit(self):
        pages = pack_atlas([(str(i), 13, 13) for i in range(3)], limit=16)
        self.assertEqual(len(pages), 3)
        for page in pages:
            self.assertEqual((page.width, page.height), (16, 16))
            for x, y, _, _ in page.placements.values():
                self.assertEqual((x % 4, y % 4), (0, 0))
        with self.assertRaises(ValueError):
            pack_atlas([('big', 17, 1)], 16)


if __name__ == '__main__':
    unittest.main()
