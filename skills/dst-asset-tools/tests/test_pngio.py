"""PNG 编译输入安全与支持范围：CRC、长度、有界解压、palette/tRNS/filters。"""
from pathlib import Path
import struct
import sys
import tempfile
import unittest
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'code'))
from pngio import decode_png, encode_png, write_png


def chunk(tag, data):
    return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', zlib.crc32(tag + data) & 0xffffffff)


def png(ctype, row, extra=b'', *, filter=0, width=2, height=1):
    header = struct.pack('>IIBBBBB', width, height, 8, ctype, 0, 0, 0)
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', header) + extra
            + chunk(b'IDAT', zlib.compress(bytes([filter]) + row)) + chunk(b'IEND', b''))


class PngTests(unittest.TestCase):
    def test_roundtrip(self):
        data = bytes([11, 22, 33, 44, 55, 66, 77, 88])
        self.assertEqual(decode_png(encode_png(2, 1, data)), (2, 1, data))

    def test_rgb_gray_grayalpha_and_palette(self):
        cases = [(2, bytes([10, 20, 30, 40, 50, 60]), b'', bytes([10, 20, 30, 255, 40, 50, 60, 255])),
                 (0, bytes([10, 20]), b'', bytes([10, 10, 10, 255, 20, 20, 20, 255])),
                 (4, bytes([10, 40, 20, 90]), b'', bytes([10, 10, 10, 40, 20, 20, 20, 90])),
                 (3, bytes([0, 1]), chunk(b'PLTE', bytes([10, 20, 30, 40, 50, 60])) + chunk(b'tRNS', bytes([0, 128])),
                  bytes([10, 20, 30, 0, 40, 50, 60, 128]))]
        for kind, raw, extra, expected in cases:
            with self.subTest(kind=kind):
                self.assertEqual(decode_png(png(kind, raw, extra)), (2, 1, expected))

    def test_gray_and_rgb_trns(self):
        self.assertEqual(decode_png(png(0, bytes([10, 20]), chunk(b'tRNS', struct.pack('>H', 10))))[2][3::4], bytes([0, 255]))
        self.assertEqual(decode_png(png(2, bytes([10, 20, 30, 20, 30, 40]),
            chunk(b'tRNS', struct.pack('>HHH', 10, 20, 30))))[2][3::4], bytes([0, 255]))

    def test_all_filters(self):
        # 一行灰度：[10,20]；prior=0，所以 Paeth/Sub = [10,10]，Average=[10,15]。
        for kind, raw in ((0, [10, 20]), (1, [10, 10]), (2, [10, 20]), (3, [10, 15]), (4, [10, 10])):
            self.assertEqual(decode_png(png(0, bytes(raw), filter=kind))[2], bytes([10] * 3 + [255] + [20] * 3 + [255]))

    def test_every_truncation_and_crc(self):
        data = encode_png(1, 1, bytes([10, 20, 30, 255]))
        for end in range(len(data)):
            with self.subTest(end=end), self.assertRaises(ValueError):
                decode_png(data[:end])
        corrupt = bytearray(data)
        corrupt[29] ^= 1
        with self.assertRaisesRegex(ValueError, 'CRC'):
            decode_png(corrupt)

    def test_decompression_size_filter_and_palette_guards(self):
        for data in (png(0, bytes([1])), png(0, bytes(100000)), png(0, bytes([1, 2]), filter=5),
                     png(3, bytes([0, 1])), png(3, bytes([2, 0]), chunk(b'PLTE', bytes(6))),
                     png(0, bytes([1, 2])) + b'extra'):
            with self.subTest(size=len(data)), self.assertRaises(ValueError):
                decode_png(data)
        with self.assertRaisesRegex(ValueError, 'budget'):
            decode_png(encode_png(2, 1, bytes(8)), max_pixels=1)

    def test_invalid_write_keeps_existing_file(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'keep.png'
            path.write_bytes(b'keep')
            with self.assertRaises(ValueError):
                write_png(path, 2, 1, bytes(4))
            self.assertEqual(path.read_bytes(), b'keep')


if __name__ == '__main__':
    unittest.main()
