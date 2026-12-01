"""BILD v6 结构校验与字节级往返；独立合成数据，无游戏依赖。"""
import math
import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'code'))
from build_bin import Build


def fixture(table=None):
    def string(value):
        data = value.encode('utf-8')
        return struct.pack('<I', len(data)) + data

    data = b'BILD' + struct.pack('<III', 6, 1, 1) + string('build')
    data += struct.pack('<I', 1) + string('atlas-0.tex')
    data += struct.pack('<II', 789, 1)
    data += struct.pack('<IIffffII', 99, 3, 0, -0.0, 4, 4, 0, 6)
    data += struct.pack('<I', 6)
    for x, y, u, v in [(0, 0, 0, 0), (4, 0, 1, 0), (4, 4, 1, 1),
                        (0, 0, 0, 0), (4, 4, 1, 1), (0, 4, 0, 1)]:
        data += struct.pack('<6f', x, y, 0, u, v, 0)
    if table is not None:
        data += struct.pack('<I', len(table))
        for h, name in table:
            data += struct.pack('<I', h) + string(name)
    return data


# 布局由上面的独立构造器计算，不依赖被测读写实现。
MATERIAL_COUNT = 16 + 4 + len('build')
SYMBOL = MATERIAL_COUNT + 4 + 4 + len('atlas-0.tex')
FRAME = SYMBOL + 8
VERTEX_COUNT = FRAME + 32
VERTEX = VERTEX_COUNT + 4
TAIL = VERTEX + 6 * 24


def changed(data, offset, fmt, value):
    data = bytearray(data)
    struct.pack_into(fmt, data, offset, value)
    return bytes(data)


class BuildBinTests(unittest.TestCase):
    def test_roundtrip_all_name_table_forms(self):
        for table in (None, [], [(789, 'sprite'), (123, 'bank')]):
            with self.subTest(table=table):
                data = fixture(table)
                parsed = Build.parse(data)
                self.assertEqual(parsed.to_bytes(), data)
                self.assertEqual(parsed.hashtab_present, table is not None)
                frame = parsed.symbols[0].frames[0]
                self.assertEqual((frame.num, frame.duration), (99, 3))
                self.assertEqual(math.copysign(1, frame.y), -1)

    def test_unknown_version(self):
        with self.assertRaisesRegex(ValueError, 'version'):
            Build.parse(changed(fixture(), 4, '<I', 999))

    def test_frame_total_mismatch(self):
        for count in (0, 2):
            with self.subTest(count=count):
                with self.assertRaisesRegex(ValueError, 'totals'):
                    Build.parse(changed(fixture(), 12, '<I', count))

    def test_every_truncated_prefix(self):
        data = fixture()
        for cut in range(len(data)):
            with self.subTest(cut=cut):
                with self.assertRaises(ValueError):
                    Build.parse(data[:cut])

    def test_truncated_table(self):
        data = fixture([(789, 'sprite')])
        for cut in range(TAIL + 1, len(data)):
            with self.subTest(cut=cut):
                with self.assertRaises(ValueError):
                    Build.parse(data[:cut])

    def test_unbounded_counts(self):
        offsets = [8, 16, MATERIAL_COUNT, MATERIAL_COUNT + 4,
                   SYMBOL + 4, VERTEX_COUNT, TAIL, TAIL + 8]
        for offset in offsets:
            with self.subTest(offset=offset):
                with self.assertRaises(ValueError):
                    Build.parse(changed(fixture([(789, 'sprite')]), offset, '<I', 0xffffffff))

    def test_vertex_reference_range(self):
        for start, count in [(7, 0), (5, 6), (0xffffffff, 3), (0, 0xffffffff)]:
            data = changed(fixture(), FRAME + 24, '<I', start)
            data = changed(data, FRAME + 28, '<I', count)
            with self.subTest(start=start, count=count):
                with self.assertRaisesRegex(ValueError, 'vertex range'):
                    Build.parse(data)

    def test_nonfinite_geometry(self):
        for offset in [FRAME + 8 + n * 4 for n in range(4)] + [VERTEX + n * 4 for n in range(6)]:
            with self.subTest(offset=offset):
                with self.assertRaisesRegex(ValueError, 'finite'):
                    Build.parse(changed(fixture(), offset, '<f', float('nan')))

    def test_invalid_utf8(self):
        data = bytearray(fixture())
        data[20] = 0xff
        with self.assertRaises(ValueError):
            Build.parse(data)

    def test_duplicate_name_hash(self):
        with self.assertRaisesRegex(ValueError, 'Duplicate'):
            Build.parse(fixture([(789, 'sprite'), (789, 'other')]))

    def test_duplicate_symbol_hash(self):
        data = fixture()
        data = changed(data, 8, '<I', 2)
        data = changed(data, 12, '<I', 2)
        data = data[:VERTEX_COUNT] + data[SYMBOL:VERTEX_COUNT] + data[VERTEX_COUNT:]
        with self.assertRaisesRegex(ValueError, 'Duplicate'):
            Build.parse(data)

    def test_empty_build_remains_valid(self):
        data = b'BILD' + struct.pack('<IIIIII', 6, 0, 0, 0, 0, 0)
        self.assertEqual(Build.parse(data).to_bytes(), data)


if __name__ == '__main__':
    unittest.main()
