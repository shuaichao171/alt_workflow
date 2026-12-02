"""可选的源实现对照，不把 Node/源项目当作默认测试依赖。"""
import copy
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET

from test_anim_decompile import fixtures, package
from anim_decompile import decompile_zip, decompile_zip_to_directory
from pngio import read_png
from anim_bin import AnimBin, AnimFrame
from build_bin import Frame

SOURCE = os.environ.get('DST_LAN_REFERENCE')


def compare_xml(test, left, right):
    test.assertEqual(left.tag, right.tag)
    ignored = {'generator', 'generator_version'}
    test.assertEqual(left.attrib.keys() - ignored, right.attrib.keys() - ignored)
    numeric = {'id', 'time', 'length', 'interval', 'x', 'y', 'angle', 'scale_x', 'scale_y',
               'pivot_x', 'pivot_y', 'dst_fps', 'dst_z'}
    for key in left.attrib.keys() - ignored:
        if key in numeric:
            a, b = float(left.get(key)), float(right.get(key))
            test.assertAlmostEqual(a, b, delta=max(1e-8, abs(a) * 1e-12))
        else:
            test.assertEqual(left.get(key), right.get(key))
    test.assertEqual(len(left), len(right))
    for a, b in zip(left, right):
        compare_xml(test, a, b)


@unittest.skipUnless(SOURCE, 'set DST_LAN_REFERENCE to compiled source project for cross-language tests')
class SourceParityTests(unittest.TestCase):
    def test_scml_and_png_match_source(self):
        build, anim, _, _ = fixtures()
        # BC3 倒序端点，2/3 两种颜色，端点 alpha 0/255；避免混入两个解码器
        # 有意保留的 alpha 插值/反预乘舍入约定差异，单独测试转换算法本身。
        indices = sum((2 + i % 2) << (i * 2) for i in range(16))
        block = bytes([255, 0]) + bytes(6) + struct.pack('<HHI', 0, 65535, indices)
        spec = (0xFFF << 20) | (6 << 17) | (1 << 13) | (1 << 9) | (2 << 4)
        tex = b'KTEX' + struct.pack('<IHHHI', spec, 4, 4, 16, 16) + block
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            source = package(root / 'source.zip', build, anim, {'atlas-0.tex': tex})
            python_out, node_out = root / 'python', root / 'node'
            decompile_zip_to_directory(source, python_out)
            script = """
const path = require('path');
const {decompileZipToDirectory} = require(path.join(process.env.DST_LAN_REFERENCE, 'out/lib/anim2/decompile'));
decompileZipToDirectory(process.argv[1], process.argv[2]).catch(e => { console.error(e); process.exitCode = 1; });
"""
            result = subprocess.run(['node', '-e', script, str(source), str(node_out)],
                                    capture_output=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            py_names = sorted(str(p.relative_to(python_out)) for p in python_out.rglob('*') if p.is_file())
            js_names = sorted(str(p.relative_to(node_out)) for p in node_out.rglob('*') if p.is_file())
            self.assertEqual(py_names, js_names)
            compare_xml(self, ET.parse(python_out / 'fixture.scml').getroot(), ET.parse(node_out / 'fixture.scml').getroot())
            for name in py_names:
                if name.endswith('.png'):
                    self.assertEqual(read_png(python_out / name), read_png(node_out / name))


    def test_python_scml_repack_preserves_animation_semantics(self):
        build, anim, tex, _ = fixtures()
        build.hash_table.clear()
        anim.hash_table.clear()
        build.symbols[0].frames = [Frame(n, 1, 1, -1, 4, 4, 0, 6) for n in (2, 99)]
        template = anim.anims[0]
        anim.anims = []
        for fps in (24, 30, 60, 23.976):
            variant = copy.deepcopy(template)
            variant.name, variant.frame_rate, variant.facing = 'literal_side', fps, 208
            # 不同 bank 避免同名同朝向的测试变体重复。
            variant.root_hash += len(anim.anims)
            variant.frames = []
            for i in range(901):
                frame = copy.deepcopy(template.frames[i % len(template.frames)])
                for element in frame.elements:
                    element.frame = 99 if i % 2 else 2
                if i % 79 == 0:
                    frame.elements.clear()
                variant.frames.append(frame)
            anim.anims.append(variant)
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            source = package(root / 'source.zip', build, anim, {'atlas-0.tex': tex})
            output = decompile_zip_to_directory(source, root / 'out')
            target = root / 'anim.bin'
            script = """
const path = require('path'), fs = require('fs');
const {packScml} = require(path.join(process.env.DST_LAN_REFERENCE, 'out/lib/anim2/pack'));
packScml(process.argv[1]).then(out => fs.writeFileSync(process.argv[2], out.files.get('anim.bin')))
.catch(e => { console.error(e); process.exitCode = 1; });
"""
            result = subprocess.run(['node', '-e', script, str(output.scml_path), str(target)],
                                    capture_output=True, timeout=60)
            self.assertEqual(result.returncode, 0, result.stderr)
            expected = AnimBin.parse(anim.to_bytes()).anims
            actual = AnimBin.parse(target.read_bytes()).anims
            self.assertEqual(len(expected), len(actual))
            for a, b in zip(expected, actual):
                self.assertEqual((a.name, a.root_hash, a.facing, a.frame_rate, len(a.frames)),
                                 (b.name, b.root_hash, b.facing, b.frame_rate, len(b.frames)))
                for x, y in zip(a.frames, b.frames):
                    self.assertEqual(x.events, y.events)
                    self.assertEqual(len(x.elements), len(y.elements))
                    for el, out in zip(sorted(x.elements, key=lambda e: -e.z), sorted(y.elements, key=lambda e: -e.z)):
                        self.assertEqual((el.symbol_hash, el.frame, el.layer_hash, el.z),
                                         (out.symbol_hash, out.frame, out.layer_hash, out.z))
                        for key in ('a', 'b', 'c', 'd', 'tx', 'ty'):
                            self.assertAlmostEqual(getattr(el, key), getattr(out, key), places=5)


@unittest.skipUnless(os.environ.get('DST_DECOMPILE_ZIP'), 'set DST_DECOMPILE_ZIP for local real-asset tests')
class RealAssetTests(unittest.TestCase):
    def test_real_asset_references_and_transforms(self):
        source = os.environ['DST_DECOMPILE_ZIP']
        build = os.environ.get('DST_DECOMPILE_BUILD')
        result = decompile_zip(source, build_zip=build)
        root = ET.fromstring(result.files[result.build_name + '.scml'])
        refs = {(f.get('id'), image.get('id')) for f in root.findall('folder') for image in f.findall('file')}
        for image in root.findall('folder/file'):
            self.assertIn(image.get('name'), result.files)
        for obj in root.findall('.//timeline/key/object'):
            self.assertIn((obj.get('folder'), obj.get('file')), refs)
        self.assertEqual(result.images, len(root.findall('folder/file')))
        # 不只检查引用存在：逐帧重建两个旋转/缩放节点的合成矩阵。
        from anim_decompile import read_archive, _find
        from test_anim_decompile import matrix, compose
        archive = read_archive(source)
        anim_path = _find(archive, 'anim.bin')
        expected = AnimBin.parse(archive[anim_path]).anims if anim_path else []
        actual = root.findall('entity/animation')
        wanted = sorted((a for a in expected if a.frames), key=lambda a: (a.root_hash, a.name, a.facing))
        got = sorted(((int(entity.get('dst_hash')), a) for entity in root.findall('entity') for a in entity.findall('animation')),
                     key=lambda item: (item[0], item[1].get('dst_name'), int(item[1].get('dst_facing'))))
        self.assertEqual(len(wanted), len(got))
        for original, (bank, output) in zip(wanted, got):
            self.assertEqual(bank, original.root_hash)
            self.assertEqual((output.get('dst_name'), int(output.get('dst_facing')), float(output.get('dst_fps'))),
                             (original.name, original.facing, original.frame_rate))
            mains = output.findall('mainline/key')
            self.assertEqual(len(mains), len(original.frames))
            tracks = {t.get('id'): t for t in output.findall('timeline')}
            for frame, main in zip(original.frames, mains):
                bones = {ref.get('id'): matrix(tracks[ref.get('timeline')].findall('key')[int(ref.get('key'))].find('bone'))
                         for ref in main.findall('bone_ref')}
                elements = sorted(frame.elements, key=lambda e: -e.z)
                self.assertEqual(len(main.findall('object_ref')), len(elements))
                for ref, el in zip(main.findall('object_ref'), elements):
                    obj = tracks[ref.get('timeline')].findall('key')[int(ref.get('key'))].find('object')
                    for a, b in zip(compose(bones[ref.get('parent')], matrix(obj)), (el.a, el.b, el.c, el.d, el.tx, el.ty)):
                        self.assertAlmostEqual(a, b, places=5)
                    self.assertEqual(int(obj.get('file')), el.frame)


if __name__ == '__main__':
    unittest.main()
