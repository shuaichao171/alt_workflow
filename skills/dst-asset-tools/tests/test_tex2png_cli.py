"""tex2png 参数与像素语义回归：固定合成块，不依赖编码器或游戏素材。"""
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'code'))
import pngio


def texture(fmt=1):
    # DXT3: alpha=136、RGB565 red=66。DXT5 使用同样独立 alpha。
    alpha = bytes([0x88] * 8) if fmt == 1 else bytes([136, 0]) + bytes(6)
    block = alpha + struct.pack('<HHI', 0x4000, 0, 0)
    spec = (0xFFF << 20) | (0b110 << 17) | (2 << 13) | (1 << 9) | (fmt << 4)
    return (b'KTEX' + struct.pack('<I', spec) +
            struct.pack('<HHHI', 4, 4, 16, 16) +
            struct.pack('<HHHI', 2, 2, 16, 16) + block * 2)


class Tex2PngCliTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / 'input.tex'
        self.source.write_bytes(texture())

    def run_cli(self, *args):
        return subprocess.run([sys.executable, '-B', str(ROOT / 'tools/tex2png.py'),
                               *map(str, args)], cwd=self.root, capture_output=True,
                              timeout=10)

    def test_raw_and_default_pixels_bc2_and_bc3(self):
        for fmt in (1, 2):
            self.source.write_bytes(texture(fmt))
            for raw, red in ((True, 66), (False, 124)):
                with self.subTest(fmt=fmt, raw=raw):
                    target = self.root / f'{fmt}-{raw}.png'
                    result = self.run_cli(self.source, target, *(['--raw'] if raw else []))
                    self.assertEqual(result.returncode, 0, result.stderr)
                    w, h, pixels = pngio.decode_png_bytes(target.read_bytes())
                    self.assertEqual((w, h), (4, 4))
                    self.assertEqual(pixels, bytes([red, 0, 0, 136]) * 16)

    def test_mip_default_output_and_options_before_input(self):
        numeric = self.root / '1'
        numeric.write_bytes(b'keep numeric filename')
        for args in ((self.source, '--mip', '1'),
                     ('--mip', '1', '--raw', self.source)):
            with self.subTest(args=args):
                result = self.run_cli(*args)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(numeric.read_bytes(), b'keep numeric filename')
                w, h, _ = pngio.decode_png_bytes(self.source.with_suffix('.png').read_bytes())
                self.assertEqual((w, h), (2, 2))

    def test_options_between_paths_and_repeated_mip_last_wins(self):
        target = self.root / 'chosen.png'
        result = self.run_cli(self.source, '--mip', '0', '--raw', target, '--mip', '1')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(pngio.decode_png_bytes(target.read_bytes())[:2], (2, 2))

    def test_bad_arguments_do_not_write(self):
        for args in ((), ('--mip',), ('--mip', 'x'), ('--mip', '-1'),
                     ('--mip', '2'), ('--unknown',), ('extra.png', 'third.png')):
            with self.subTest(args=args):
                call = args if not args else (self.source, *args)
                result = self.run_cli(*call)
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn(b'Traceback', result.stderr)
                self.assertEqual(list(self.root.iterdir()), [self.source])


if __name__ == '__main__':
    unittest.main()
