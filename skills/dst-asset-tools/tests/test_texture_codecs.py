"""RGB888/RGBA8888 容器往返及 BC1/BC2/BC3 颜色模式的合成回归。"""
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL_ROOT / 'code'))
import dxt
import ktex
import pngio


def rgba_bytes(pixels):
    return bytes(channel for pixel in pixels for channel in pixel)


class UncompressedTextureTests(unittest.TestCase):
    PIXELS = [
        (10, 20, 30, 0), (20, 40, 60, 64),
        (30, 60, 90, 128), (40, 80, 120, 192),
        (50, 100, 150, 255), (60, 120, 180, 128),
        (70, 140, 210, 64), (80, 160, 240, 0),
    ]
    LEVELS = [
        (4, 2, PIXELS),
        (2, 1, [(35, 70, 105, 111), (55, 110, 165, 96)]),
        (1, 1, [(45, 90, 135, 103)]),
    ]

    def assert_texture(self, texture, fmt, levels):
        bpp = 3 if fmt == ktex.FORMAT_RGB888 else 4
        encoded = texture.to_bytes()
        parsed = ktex.KTex.parse(encoded)
        self.assertEqual(parsed.fmt, fmt)
        self.assertEqual(len(parsed.mips), len(levels))
        self.assertEqual(len(encoded), 8 + 10 * len(levels) +
                         sum(w * h * bpp for w, h, _ in levels))
        for index, (w, h, pixels) in enumerate(levels):
            with self.subTest(level=index, fmt=fmt):
                expected_rgba = rgba_bytes([
                    p[:3] + (255,) if bpp == 3 else p for p in pixels
                ])
                # 独立固定像素期望：容器每行由下到上，RGB 不含 alpha 字节。
                expected_payload = bytes(
                    channel
                    for y in reversed(range(h))
                    for pixel in pixels[y * w:(y + 1) * w]
                    for channel in pixel[:bpp]
                )
                self.assertEqual(texture.mips[index],
                                 [w, h, w * bpp, w * h * bpp, expected_payload])
                self.assertEqual(parsed.mips[index], texture.mips[index])
                self.assertEqual(parsed.decode_mip(index), expected_rgba)

    def test_single_mip_rgb_and_rgba_round_trip(self):
        for fmt in (ktex.FORMAT_RGB888, ktex.FORMAT_RGBA8888):
            for premultiplied in (False, True):
                with self.subTest(fmt=fmt, premultiplied=premultiplied):
                    source = bytearray(rgba_bytes(self.PIXELS))
                    texture = ktex.KTex.from_rgba(
                        source, 4, 2, fmt=fmt, mips=False,
                        premultiplied=premultiplied)
                    self.assertEqual(source, rgba_bytes(self.PIXELS))
                    self.assertFalse(texture.premultiplied)
                    self.assert_texture(texture, fmt, self.LEVELS[:1])

    def test_full_mip_rgb_and_rgba_round_trip(self):
        for fmt in (ktex.FORMAT_RGB888, ktex.FORMAT_RGBA8888):
            with self.subTest(fmt=fmt):
                texture = ktex.KTex.from_rgba(
                    rgba_bytes(self.PIXELS), 4, 2, fmt=fmt)
                self.assert_texture(texture, fmt, self.LEVELS)

    def test_one_column_and_single_pixel_mips(self):
        pixels = [(10, 20, 30, 10), (30, 40, 50, 30),
                  (70, 80, 90, 70), (110, 120, 130, 110)]
        levels = [(1, 4, pixels),
                  (1, 2, [(20, 30, 40, 20), (90, 100, 110, 90)]),
                  (1, 1, [(55, 65, 75, 55)])]
        for fmt in (ktex.FORMAT_RGB888, ktex.FORMAT_RGBA8888):
            with self.subTest(fmt=fmt):
                texture = ktex.KTex.from_rgba(rgba_bytes(pixels), 1, 4, fmt=fmt)
                self.assert_texture(texture, fmt, levels)
                texture = ktex.KTex.from_rgba(rgba_bytes(pixels[:1]), 1, 1, fmt=fmt)
                self.assert_texture(texture, fmt, [(1, 1, pixels[:1])])

    def test_png2tex_cli_rgb_and_rgba(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'source.png'
            source.write_bytes(pngio.encode_png_bytes(4, 2, rgba_bytes(self.PIXELS)))
            for name, fmt in (('rgb', ktex.FORMAT_RGB888),
                              ('rgba', ktex.FORMAT_RGBA8888)):
                for mips in (False, True):
                    with self.subTest(fmt=name, mips=mips):
                        target = root / f'{name}-{mips}.tex'
                        args = [sys.executable, '-B', str(SKILL_ROOT / 'tools' / 'png2tex.py'),
                                str(source), str(target), '--fmt', name]
                        if not mips:
                            args.append('--no-mips')
                        result = subprocess.run(args, capture_output=True, text=True, check=False)
                        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                        texture = ktex.KTex.parse(target.read_bytes())
                        self.assert_texture(texture, fmt, self.LEVELS if mips else self.LEVELS[:1])


class BlockColorModeTests(unittest.TestCase):
    # BC1: c0 > c1 为四色，否则 index 3 是透明黑；BC2/3 始终四色。
    # https://learn.microsoft.com/en-us/windows/win32/direct3d9/opaque-and-1-bit-alpha-textures
    INDICES = sum((i % 4) << (2 * i) for i in range(16))

    def test_bc1_all_indices_endpoint_orders_and_equal(self):
        for convention in ('ktech', 'bcdec'):
            midpoint = 127 if convention == 'ktech' else 128
            cases = [
                (0xF800, 0x001F, [(255, 0, 0, 255), (0, 0, 255, 255),
                                  (170, 0, 85, 255), (85, 0, 170, 255)]),
                (0x001F, 0xF800, [(0, 0, 255, 255), (255, 0, 0, 255),
                                  (midpoint, 0, midpoint, 255), (0, 0, 0, 0)]),
                (0x07E0, 0x07E0, [(0, 255, 0, 255)] * 3 + [(0, 0, 0, 0)]),
            ]
            for c0, c1, colors in cases:
                with self.subTest(convention=convention, c0=c0, c1=c1):
                    block = struct.pack('<HHI', c0, c1, self.INDICES)
                    expected = rgba_bytes(colors * 4)
                    self.assertEqual(dxt.decode_bc1(block, 4, 4, convention=convention), expected)
                    out = bytearray(64)
                    self.assertEqual(dxt.decode_bc1(block, 4, 4, out, convention), expected)
                    self.assertEqual(out, expected)

    def test_bc1_clipped_blocks_keep_opaque_and_transparent_modes(self):
        opaque = struct.pack('<HHI', 0xF800, 0x001F, 0xFFFFFFFF)
        transparent = struct.pack('<HHI', 0x001F, 0xF800, 0xFFFFFFFF)
        expected_row = [(85, 0, 170, 255)] * 4 + [(0, 0, 0, 0)]
        for convention in ('ktech', 'bcdec'):
            with self.subTest(convention=convention):
                self.assertEqual(dxt.decode_bc1(opaque + transparent, 5, 3,
                                               convention=convention),
                                 rgba_bytes(expected_row * 3))

    def test_bc23_four_colors_ignore_endpoint_order(self):
        cases = [
            (0xF800, 0x001F, [(255, 0, 0), (0, 0, 255), (170, 0, 85), (85, 0, 170)]),
            (0x001F, 0xF800, [(0, 0, 255), (255, 0, 0), (85, 0, 170), (170, 0, 85)]),
            (0x07E0, 0x07E0, [(0, 255, 0)] * 4),
        ]
        for mode in ('bc2', 'bc3'):
            # 固定非透明 alpha，特别防止颜色 index 3 覆盖独立 alpha 块。
            alpha = bytes([0x88] * 8) if mode == 'bc2' else bytes([136, 0]) + bytes(6)
            for convention in ('ktech', 'bcdec'):
                for c0, c1, colors in cases:
                    with self.subTest(mode=mode, convention=convention, c0=c0, c1=c1):
                        block = alpha + struct.pack('<HHI', c0, c1, self.INDICES)
                        expected = rgba_bytes([c + (136,) for c in colors] * 4)
                        self.assertEqual(dxt.decode_bc23(block, 4, 4, mode,
                                                        convention=convention), expected)


if __name__ == '__main__':
    unittest.main()
