"""反编译依赖：BC2/BC3 倒序端点四色插值及内存 PNG 编码。"""
import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'code'))
import dxt
from pngio import encode_png, write_png, read_png


class TextureDependencyTests(unittest.TestCase):
    def test_bc23_always_use_four_colors(self):
        for mode in ('bc2', 'bc3'):
            for convention in ('ktech', 'bcdec'):
                for c0, c1 in ((0, 65535), (65535, 0), (0, 0)):
                    with self.subTest(mode=mode, convention=convention, c0=c0, c1=c1):
                        # alpha 全不透明，颜色索引为 0/1/2/3 循环。
                        alpha = bytes([255] * 8) if mode == 'bc2' else bytes([255, 0]) + bytes(6)
                        indices = sum((i % 4) << (2 * i) for i in range(16))
                        block = alpha + struct.pack('<HHI', c0, c1, indices)
                        decoded = dxt.decode_bc23(block, 4, 4, mode, convention=convention)
                        if c0 == c1:
                            expected = [0, 0, 0, 0]
                        elif c0 > c1:
                            expected = [255, 0, 170, 85]
                        else:
                            expected = [0, 255, 85, 170]
                        self.assertEqual([decoded[i * 4] for i in range(4)], expected)
                        self.assertEqual(decoded[3::4], bytes([255] * 16))

    def test_png_memory_and_file_encoders_match(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'test.png'
            raw = bytes([20, 40, 60, 128, 80, 90, 100, 255])
            write_png(path, 2, 1, raw)
            self.assertEqual(path.read_bytes(), encode_png(2, 1, raw))
            self.assertEqual(read_png(path), (2, 1, raw))
        with self.assertRaises(ValueError):
            encode_png(0, 1, b'')


if __name__ == '__main__':
    unittest.main()
