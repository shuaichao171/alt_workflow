"""合并两套转换入口后的多素材往返与内存 PNG 兼容回归。"""
from pathlib import Path
import tempfile
import unittest
import xml.etree.ElementTree as ET

from test_anim_decompile import fixtures, package, quad
from test_anim_compile import compare_anim
from anim_compile import compile_scml, compile_scml_to_zip
from anim_decompile import decompile_zip_to_directory
from build_bin import Build, Symbol, Frame
from klei_hash import klei_hash
from ktex import KTex
from pngio import read_png, encode_png_bytes, decode_png_bytes


class IntegrationTests(unittest.TestCase):
    def test_two_symbols_pixels_reflection_and_fps(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            build, anim, tex, _ = fixtures()
            second_hash = klei_hash('second_sprite')
            second = Symbol(namehash=second_hash)
            second.frames = [Frame(2, 3, 1, -1, 4, 4, 6, 6)]
            build.symbols.append(second)
            build.hash_table[second_hash] = 'second_sprite'
            anim.hash_table[second_hash] = 'second_sprite'
            build.materials.append('atlas-1.tex')
            build.alphaverts.extend(quad(-1, -3, 4, 4, page=1))
            blue = bytes([0, 0, 255, 255] * 16)
            tex2 = KTex.from_rgba(blue, 4, 4, fmt=4, mips=False).to_bytes()
            anim.anims[0].frame_rate = 24
            for frame in anim.anims[0].frames:
                frame.elements[1].symbol_hash = second_hash
            source = package(root / 'source.zip', build, anim,
                             {'atlas-0.tex': tex, 'atlas-1.tex': tex2})
            first = decompile_zip_to_directory(source, root / 'before')
            compiled = compile_scml_to_zip(first.scml_path, root / 'out.zip',
                                           texture_format='rgba', mips=False)
            compare_anim(self, anim.to_bytes(), compiled.files['anim.bin'])
            second = decompile_zip_to_directory(root / 'out.zip', root / 'after')
            images = list(first.output_directory.rglob('*.png'))
            self.assertEqual(len(images), 6)
            for image in images:
                self.assertEqual(read_png(image), read_png(
                    second.output_directory / image.relative_to(first.output_directory)))

    def test_build_override_keeps_prefab_image_paths(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            build, anim, tex, _ = fixtures()
            source = package(root / 'source.zip', build, anim, {'atlas-0.tex': tex})
            project = decompile_zip_to_directory(source, root / 'project')
            tree = ET.parse(project.scml_path)
            images = project.output_directory / project.scml_path.stem
            images.mkdir()
            for index, file in enumerate(tree.findall('folder/file')):
                (images / f'{index}.png').write_bytes(
                    (project.output_directory / file.get('name')).read_bytes())
                file.set('name', f'%(prefab)s/{index}.png')
            tree.write(project.scml_path, encoding='utf-8')
            compiled = compile_scml(project.scml_path, build_name='new_build',
                                    texture_format='rgba', mips=False)
            self.assertEqual(Build.parse(compiled.files['build.bin']).name, 'new_build')
            compare_anim(self, anim.to_bytes(), compiled.files['anim.bin'])

    def test_png_byte_api_preserves_pixels_and_validation(self):
        rgba = bytes([1, 2, 3, 4, 10, 20, 30, 255])
        png = encode_png_bytes(2, 1, rgba)
        self.assertEqual(decode_png_bytes(png), (2, 1, rgba))
        damaged = bytearray(png)
        damaged[29] ^= 1  # IHDR CRC
        with self.assertRaisesRegex(ValueError, 'CRC'):
            decode_png_bytes(damaged)
        with self.assertRaises(ValueError):
            decode_png_bytes(png, max_pixels=1)


if __name__ == '__main__':
    unittest.main()
