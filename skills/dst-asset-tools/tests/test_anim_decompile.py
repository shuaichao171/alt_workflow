"""内置动画反编译回归；仅合成素材，不依赖外部可执行文件。"""
import copy
import json
import math
import os
from pathlib import Path
import random
import struct
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'code'))
import anim_decompile as dc
from anim_bin import Anim, AnimBin, AnimFrame, Element
from build_bin import Build, Symbol, Frame
from klei_hash import klei_hash
from ktex import KTex
from pngio import read_png

H, LAYER, BANK, EVENT = [klei_hash(name) for name in ('sprite', 'layer', 'bank', 'event')]
TOOL = Path(__file__).resolve().parents[1] / 'tools' / 'decompile_anim.py'


def quad(x, y, w, h, page=0, u1=1, v0=0):
    return [struct.pack('<6f', px, py, 0, u, v, page) for px, py, u, v in
            [(x, y, 0, 1), (x + w, y, u1, 1), (x + w, y + h, u1, v0),
             (x, y, 0, 1), (x + w, y + h, u1, v0), (x, y + h, 0, v0)]]


def fixtures():
    raw = bytes(channel for y in range(4) for x in range(4)
                for channel in (20 + x * 40, 30 + y * 40, 80, 128 if x >= 2 else 255))
    tex = KTex.from_rgba(raw, 4, 4, fmt=4, mips=False).to_bytes()
    build = Build()
    build.name, build.materials = 'fixture', ['atlas-0.tex']
    build.hash_table = dict(zip((H, LAYER, BANK, EVENT), ('sprite', 'layer', 'bank', 'event')))
    symbol = Symbol(namehash=H)
    symbol.frames = [Frame(2, 3, 1, -1, 4, 4, 0, 6)]
    build.symbols = [symbol]
    build.alphaverts = quad(-1, -3, 4, 4)
    source = AnimBin()
    source.hash_table = build.hash_table.copy()
    matrices = [(1, 0, 0, 1, 12, -7), (-1, .2, .6, 2, 9, 4),
                (0, 0, 2, 3, -10, 2), (0, 0, 0, 0, 3, 4)]
    anim = Anim('idle', 5, BANK)
    for i, matrix in enumerate(matrices):
        frame = AnimFrame()
        frame.elements = [Element(H, 2 + i % 3, LAYER, *matrix, 0),
                          Element(H, 2, LAYER, 1, 0, 0, 1, 0, 0, 3)]
        frame.events = [EVENT, H, EVENT] if i == 1 else []
        anim.frames.append(frame)
    source.anims = [anim]
    return build, source, tex, raw


def package(path, build=None, anim=None, textures=None, prefix=''):
    with zipfile.ZipFile(path, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
        if build is not None:
            archive.writestr(prefix + 'build.bin', build.to_bytes())
        if anim is not None:
            archive.writestr(prefix + 'anim.bin', anim.to_bytes())
        for name, payload in (textures or {}).items():
            archive.writestr(prefix + name, payload)
    return path


def xml(result):
    return ET.fromstring(result.files[result.build_name + '.scml'])


def matrix(node):
    angle = -math.radians(float(node.get('angle', '0')))
    sx, sy = float(node.get('scale_x', '1')), float(node.get('scale_y', '1'))
    c, s = math.cos(angle), math.sin(angle)
    return c * sx, s * sx, -s * sy, c * sy, float(node.get('x', '0')), -float(node.get('y', '0'))


def compose(a, b):
    return (a[0] * b[0] + a[2] * b[1], a[1] * b[0] + a[3] * b[1],
            a[0] * b[2] + a[2] * b[3], a[1] * b[2] + a[3] * b[3],
            a[0] * b[4] + a[2] * b[5] + a[4], a[1] * b[4] + a[3] * b[5] + a[5])


class DecompileTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.build, self.anim, self.tex, self.raw = fixtures()
        self.input = self.pack()

    def pack(self, name='fixture.zip', build=True, anim=True, textures=None, prefix=''):
        return package(self.root / name, self.build if build else None,
                       self.anim if anim else None,
                       {'atlas-0.tex': self.tex} if textures is None else textures, prefix)

    def png(self, result, filename):
        path = self.root / 'decoded.png'
        path.write_bytes(result.files[filename])
        return read_png(path)

    def test_images_canvas_pivot_alpha_and_held_ids(self):
        result = dc.decompile_zip(self.input)
        root = xml(result)
        self.assertEqual((result.animations, result.images, result.warnings), (1, 3, []))
        files = root.findall('folder/file')
        self.assertEqual([int(f.get('id')) for f in files], [2, 3, 4])
        for file in files:
            self.assertEqual(float(file.get('pivot_x')), .25)
            self.assertEqual(float(file.get('pivot_y')), .25)
            self.assertEqual(self.png(result, file.get('name')), (4, 4, self.raw))

    def test_matrices_duplicate_layers_depth_directions_and_events(self):
        root = xml(dc.decompile_zip(self.input))
        anim = root.find('entity/animation')
        self.assertEqual((anim.get('name'), anim.get('dst_name'), anim.get('dst_facing')),
                         ('idle_side', 'idle', '5'))
        self.assertEqual([k.get('time') for k in anim.findall('mainline/key')], ['0', '33', '67', '100'])
        tracks = {t.get('id'): t for t in anim.findall('timeline')}
        for frame, main in zip(self.anim.anims[0].frames, anim.findall('mainline/key')):
            bones = {ref.get('id'): matrix(tracks[ref.get('timeline')].findall('key')[int(ref.get('key'))].find('bone'))
                     for ref in main.findall('bone_ref')}
            elements = sorted(frame.elements, key=lambda e: -e.z)
            for ref, el in zip(main.findall('object_ref'), elements):
                obj = tracks[ref.get('timeline')].findall('key')[int(ref.get('key'))].find('object')
                actual = compose(bones[ref.get('parent')], matrix(obj))
                for a, b in zip(actual, (el.a, el.b, el.c, el.d, el.tx, el.ty)):
                    self.assertAlmostEqual(a, b, places=6)
                self.assertEqual(int(obj.get('file')), el.frame)
                self.assertEqual(float(ref.get('dst_z')), el.z)
        event_keys = [(e.get('dst_hash'), k.get('time'), int(k.get('dst_order')))
                      for e in anim.findall('eventline') for k in e.findall('key')]
        self.assertEqual(sorted(event_keys, key=lambda item: item[2]),
                         [(str(EVENT), '33', 0), (str(H), '33', 1), (str(EVENT), '33', 2)])

    def test_absolute_timing_at_four_frame_rates(self):
        for fps in (24, 30, 60, 23.976):
            with self.subTest(fps=fps):
                self.anim.anims[0].frame_rate = fps
                self.anim.anims[0].frames = [AnimFrame() for _ in range(901)]
                source = self.pack()
                parsed = AnimBin.parse(self.anim.to_bytes()).anims[0]
                anim = xml(dc.decompile_zip(source)).find('entity/animation')
                self.assertEqual(anim.get('dst_frame_count'), '901')
                self.assertEqual(float(anim.get('dst_fps')), parsed.frame_rate)
                self.assertEqual([int(k.get('time')) for k in anim.findall('mainline/key')],
                    [math.floor(i * 1000 / parsed.frame_rate + .5) for i in range(901)])
                self.assertEqual(int(anim.get('length')), math.floor(901000 / parsed.frame_rate + .5))

    def test_separate_build_and_nested_package(self):
        build = self.pack('build.zip', anim=False, prefix='nested/')
        anim = self.pack('anim.zip', build=False, textures={})
        with self.assertRaisesRegex(ValueError, 'separate build'):
            dc.decompile_zip(anim)
        self.assertEqual(dc.decompile_zip(anim, build_zip=build).images, 3)
        self.assertEqual(dc.decompile_zip(build).animations, 0)

    def test_sparse_frame_and_literal_suffix_metadata(self):
        symbol = self.build.symbols[0]
        symbol.frames = [Frame(99, 1, 1, -1, 4, 4, 0, 6), Frame(2, 1, 1, -1, 4, 4, 0, 6)]
        for frame in self.anim.anims[0].frames:
            for element in frame.elements:
                element.frame = 99
        self.anim.anims[0].name, self.anim.anims[0].facing = 'walk_up', 208
        result = dc.decompile_zip(self.pack())
        self.assertEqual([f.get('id') for f in xml(result).findall('folder/file')], ['2', '99'])
        anim = xml(result).find('entity/animation')
        self.assertEqual((anim.get('name'), anim.get('dst_name'), anim.get('dst_facing')), ('walk_up', 'walk_up', '208'))
        self.assertTrue(any('Nonstandard facing' in w for w in result.warnings))

    def test_missing_images_require_opt_in_and_keep_hash(self):
        for frame in self.anim.anims[0].frames:
            frame.elements[0].frame = 99
            frame.elements[1].symbol_hash = 1234567
        source = self.pack()
        with self.assertRaisesRegex(ValueError, 'unavailable'):
            dc.decompile_zip(source)
        result = dc.decompile_zip(source, missing_images='placeholder')
        root = xml(result)
        self.assertEqual(len(root.findall('folder')), 2)
        for folder in root.findall('folder'):
            ids = [f.get('id') for f in folder.findall('file')]
            self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(result.images, 5)
        self.assertEqual(self.png(result, '_missing_1234567/2.png'), (1, 1, bytes(4)))
        self.assertTrue(result.warnings)
        with self.assertRaises(ValueError):
            dc.decompile_zip(source, missing_images='anything')

    def test_absent_or_invalid_names_use_hash_not_global_guess(self):
        self.build.hash_table.clear()
        self.anim.hash_table.clear()
        result = dc.decompile_zip(self.pack())
        self.assertEqual(xml(result).find('folder').get('name'), f'symbol_hash_{H}')
        self.assertEqual(xml(result).find('entity').get('dst_hash'), str(BANK))
        self.build.hash_table[H] = 'wrong'
        result = dc.decompile_zip(self.pack())
        self.assertEqual(xml(result).find('folder').get('name'), f'symbol_hash_{H}')

    def test_empty_animation_is_skipped(self):
        self.anim.anims[0].frames.clear()
        result = dc.decompile_zip(self.pack())
        self.assertEqual(result.animations, 0)
        self.assertIsNone(xml(result).find('entity/animation'))
        self.assertTrue(any('Skipped empty' in warning for warning in result.warnings))

    def test_trimmed_multipage_canvas(self):
        self.build.materials.append('atlas-1.tex')
        self.build.symbols[0].frames = [Frame(0, 1, 4, -4, 8, 8, 0, 12)]
        self.build.alphaverts = quad(0, -8, 2, 2, u1=.5, v0=.5) + quad(4, -4, 2, 2, page=1, u1=.5, v0=.5)
        raw2 = bytes([0, 0, 240, 255] * 16)
        tex2 = KTex.from_rgba(raw2, 4, 4, fmt=4, mips=False).to_bytes()
        source = self.pack(anim=False, textures={'atlas-0.tex': self.tex, 'atlas-1.tex': tex2})
        result = dc.decompile_zip(source)
        file = xml(result).find('folder/file')
        width, height, rgba = self.png(result, file.get('name'))
        self.assertEqual((width, height, float(file.get('pivot_x')), float(file.get('pivot_y'))), (8, 8, 0, 0))
        expected = bytearray(8 * 8 * 4)
        for y in range(2):
            for x in range(2):
                expected[(y * 8 + x) * 4:(y * 8 + x) * 4 + 4] = self.raw[(y * 4 + x) * 4:(y * 4 + x) * 4 + 4]
                expected[((y + 4) * 8 + x + 4) * 4:((y + 4) * 8 + x + 4) * 4 + 4] = bytes([0, 0, 240, 255])
        self.assertEqual(rgba, expected)

    def test_degenerate_triangles_leave_transparent_canvas(self):
        self.build.alphaverts = [struct.pack('<6f', 0, 0, 0, 0, 0, 0)] * 6
        result = dc.decompile_zip(self.pack())
        self.assertEqual(self.png(result, 'sprite/sprite-2.png'), (4, 4, bytes(64)))

    def test_malformed_build_geometry_is_rejected(self):
        for mode in ('duration', 'overlap', 'triangle-count', 'negative-size', 'page', 'uv', 'mixed-pages'):
            build = copy.deepcopy(self.build)
            if mode == 'duration':
                build.symbols[0].frames[0].duration = 0
            elif mode == 'overlap':
                build.symbols[0].frames.append(copy.deepcopy(build.symbols[0].frames[0]))
            elif mode == 'triangle-count':
                build.symbols[0].frames[0].av_count = 5
            elif mode == 'negative-size':
                build.symbols[0].frames[0].w = -1
            else:
                vertex = list(struct.unpack('<6f', build.alphaverts[0]))
                vertex[3 if mode == 'uv' else 5] = 2 if mode != 'mixed-pages' else 1
                build.alphaverts[0] = struct.pack('<6f', *vertex)
                if mode == 'mixed-pages':
                    build.materials.append('atlas-1.tex')
            with self.subTest(mode=mode):
                source = package(self.root / 'invalid.zip', build, self.anim, {'atlas-0.tex': self.tex})
                with self.assertRaises(ValueError):
                    dc.decompile_zip(source)

    def test_malformed_and_unsupported_textures(self):
        for payload in (b'KTEX', self.tex[:-1], self.tex[:8], b'not tex'):
            with self.subTest(length=len(payload)):
                source = self.pack(textures={'atlas-0.tex': payload})
                with self.assertRaises(ValueError):
                    dc.decompile_zip(source)
        bad = bytearray(self.tex)
        spec = struct.unpack_from('<I', bad, 4)[0]
        struct.pack_into('<I', bad, 4, spec & ~(31 << 4))
        with self.assertRaisesRegex(ValueError, 'Unsupported atlas'):
            dc.decompile_zip(self.pack(textures={'atlas-0.tex': bad}))

    def test_missing_atlas(self):
        with self.assertRaisesRegex(ValueError, 'Missing atlas'):
            dc.decompile_zip(self.pack(textures={}))

    def test_budget_guards(self):
        for constant, budget in (('MAX_FILES', 2), ('MAX_PIXELS', 1), ('MAX_KEYS', 1),
                                 ('MAX_OUTPUT', 10), ('MAX_TOTAL_PIXELS', 1), ('MAX_ZIP', 1), ('MAX_EXPANDED', 1)):
            with self.subTest(constant=constant), patch.object(dc, constant, budget):
                with self.assertRaisesRegex(ValueError, 'budget'):
                    dc.decompile_zip(self.input)

    def test_safe_paths_and_duplicates(self):
        for name in ('../escape', '/absolute', 'C:/absolute', 'nested/../escape'):
            path = self.root / 'bad.zip'
            with zipfile.ZipFile(path, 'w') as archive:
                archive.writestr(name, b'x')
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'Unsafe'):
                dc.decompile_zip(path)
        for names in (('A.bin', 'a.bin'), ('nested/build.bin', 'other/build.bin')):
            path = self.root / 'duplicate.zip'
            with zipfile.ZipFile(path, 'w') as archive:
                for name in names:
                    archive.writestr(name, b'x')
            with self.assertRaisesRegex(ValueError, 'Duplicate|Multiple'):
                dc.decompile_zip(path)

    def test_crc_and_symlink_archive_entries(self):
        path = self.root / 'bad.zip'
        with zipfile.ZipFile(path, 'w', zipfile.ZIP_STORED) as archive:
            archive.writestr('build.bin', b'payload')
        data = bytearray(path.read_bytes())
        data[30 + len('build.bin')] ^= 255
        path.write_bytes(data)
        with self.assertRaises(zipfile.BadZipFile):
            dc.decompile_zip(path)
        with zipfile.ZipFile(path, 'w') as archive:
            entry = zipfile.ZipInfo('link')
            entry.external_attr = 0o120777 << 16
            archive.writestr(entry, b'elsewhere')
        with self.assertRaisesRegex(ValueError, 'linked'):
            dc.decompile_zip(path)

    def test_publish_no_overwrite_and_input_unchanged(self):
        original = self.input.read_bytes()
        dest = self.root / 'out'
        result = dc.decompile_zip_to_directory(self.input, dest)
        self.assertTrue(result.scml_path.is_file())
        before = result.scml_path.read_bytes()
        with self.assertRaisesRegex(ValueError, 'already exists'):
            dc.decompile_zip_to_directory(self.input, dest)
        self.assertEqual(result.scml_path.read_bytes(), before)
        self.assertEqual(self.input.read_bytes(), original)
        self.assertFalse(list(self.root.glob('.anim-decompile-*')))

    def test_failed_conversion_leaves_no_output(self):
        self.anim.anims[0].frames[0].elements[0].frame = 999
        dest = self.root / 'failed'
        with self.assertRaises(ValueError):
            dc.decompile_zip_to_directory(self.pack(), dest)
        self.assertFalse(dest.exists())
        self.assertFalse(list(self.root.glob('.anim-decompile-*')))

    def test_cli_separate_build_json_and_failure(self):
        source = self.pack('anim.zip', build=False, textures={})
        build = self.pack('build.zip', anim=False)
        dest = self.root / 'cli-out'
        args = [sys.executable, str(TOOL), str(source), str(dest), '--build-zip', str(build), '--json']
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1')
        result = subprocess.run(args, capture_output=True, timeout=10, env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['images'], 3)
        result = subprocess.run(args, capture_output=True, timeout=10, env=env)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn(b'Traceback', result.stderr)

    def test_disk_names_and_xml_escaping(self):
        self.build.name = 'CON'
        result = dc.decompile_zip(self.pack())
        self.assertEqual(result.build_name, '_CON')
        self.anim.anims[0].name = 'idle<&"'
        result = dc.decompile_zip(self.pack())
        self.assertEqual(xml(result).find('entity/animation').get('dst_name'), 'idle<&"')

    def test_bad_xml_and_unsafe_timing_are_rejected(self):
        for name in ('bad\x00name', 'bad\ufffename'):
            self.anim.anims[0].name = name
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'XML string'):
                dc.decompile_zip(self.pack())
        self.anim.anims[0].name = 'idle'
        self.anim.anims[0].frame_rate = 1e-30
        with self.assertRaisesRegex(ValueError, 'timing range'):
            dc.decompile_zip(self.pack())

    def test_casefold_folder_and_file_directory_collisions(self):
        symbol = Symbol(namehash=klei_hash('other'))
        symbol.frames = copy.deepcopy(self.build.symbols[0].frames)
        self.build.symbols.append(symbol)
        # 不同原名经磁盘安全化后产生大小写冲突。
        for h, name in ((H, 'a?'), (symbol.namehash, 'A*')):
            if h == H:
                self.build.symbols[0].namehash = klei_hash(name)
            else:
                symbol.namehash = klei_hash(name)
            self.build.hash_table[klei_hash(name)] = name
        with self.assertRaisesRegex(ValueError, 'folder collision'):
            dc.decompile_zip(self.pack(anim=False))
        self.build, self.anim, self.tex, self.raw = fixtures()
        name = 'fixture.scml'
        self.build.symbols[0].namehash = klei_hash(name)
        self.build.hash_table[klei_hash(name)] = name
        with self.assertRaisesRegex(ValueError, 'path collision'):
            dc.decompile_zip(self.pack(anim=False))

    def test_destination_created_during_conversion_is_not_overwritten(self):
        dest = self.root / 'racing'
        convert = dc.decompile_zip

        def race(*args, **kwargs):
            result = convert(*args, **kwargs)
            dest.mkdir()
            (dest / 'keep.txt').write_bytes(b'user data')
            return result

        with patch.object(dc, 'decompile_zip', side_effect=race):
            with self.assertRaises(FileExistsError):
                dc.decompile_zip_to_directory(self.input, dest)
        self.assertEqual(list(dest.iterdir()), [dest / 'keep.txt'])
        self.assertEqual((dest / 'keep.txt').read_bytes(), b'user data')
        self.assertFalse(list(self.root.glob('.anim-decompile-*')))

    def test_long_unicode_disk_names_fit_component_limit(self):
        self.build.name = '中文' * 120
        result = dc.decompile_zip(self.pack())
        self.assertLessEqual(len(result.build_name.encode('utf-8')), 120)

    def test_random_affine_decomposition(self):
        rng = random.Random(2026)
        for _ in range(1000):
            original = [rng.uniform(-20, 20) for _ in range(6)]
            outer, inner, sx, sy = dc.decompose_affine(original)
            bone = ET.Element('bone', x=str(original[4]), y=str(-original[5]), angle=str(-outer), scale_x=str(sx), scale_y=str(sy))
            obj = ET.Element('object', angle=str(-inner))
            for a, b in zip(compose(matrix(bone), matrix(obj)), original):
                self.assertAlmostEqual(a, b, places=9)


if __name__ == '__main__':
    unittest.main()
