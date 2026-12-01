"""ANIM 字节级往返与损坏输入回归：不依赖游戏资源或外部工具。"""
import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'code'))
from anim_bin import AnimBin


def fixture(table=None):
    """独立构造含方向、事件、矩阵的 ANIM v4，避免读写器互证。"""
    def string(value):
        data = value.encode('utf-8')
        return struct.pack('<I', len(data)) + data

    data = b'ANIM' + struct.pack('<IIIII', 4, 1, 1, 2, 1)
    data += string('idle') + struct.pack('<BIfI', 5, 123, 24.0, 1)
    data += struct.pack('<ffffIII', 1, 2, 3, 4, 2, 456, 456)
    data += struct.pack('<I', 1)
    data += struct.pack('<IIIfffffff', 789, 99, 321, -1, .5, .25, 2, 10, -20, -1.25)
    if table is not None:
        data += struct.pack('<I', len(table))
        for hash_value, name in table:
            data += struct.pack('<I', hash_value) + string(name)
    return data


class AnimNameTableTests(unittest.TestCase):
    def test_explicit_empty_table_roundtrip(self):
        data = fixture([])
        parsed = AnimBin.parse(data)
        self.assertEqual(parsed.to_bytes(), data)
        self.assertTrue(parsed.hashtab_present)
        self.assertEqual(parsed.hash_table, {})

    def test_absent_table_roundtrip(self):
        data = fixture()
        parsed = AnimBin.parse(data)
        self.assertEqual(parsed.to_bytes(), data)
        self.assertFalse(parsed.hashtab_present)

    def test_nonempty_table_preserves_order(self):
        table = [(789, 'sprite'), (123, 'bank'), (321, 'layer')]
        data = fixture(table)
        parsed = AnimBin.parse(data)
        self.assertEqual(parsed.to_bytes(), data)
        self.assertTrue(parsed.hashtab_present)
        self.assertEqual(list(parsed.hash_table.items()), table)

    def test_clear_parsed_table_keeps_count_field(self):
        parsed = AnimBin.parse(fixture([(789, 'sprite')]))
        parsed.hash_table.clear()
        self.assertEqual(parsed.to_bytes(), fixture([]))

    def test_new_document_keeps_legacy_default(self):
        doc = AnimBin()
        self.assertEqual(doc.to_bytes(), b'ANIM' + struct.pack('<IIIII', 4, 0, 0, 0, 0))
        doc.hashtab_present = True
        self.assertEqual(doc.to_bytes()[-4:], bytes(4))
        self.assertEqual(len(doc.to_bytes()), 28)

    def test_add_table_to_document_without_table(self):
        parsed = AnimBin.parse(fixture())
        parsed.hash_table[789] = 'sprite'
        self.assertEqual(parsed.to_bytes(), fixture([(789, 'sprite')]))

    def test_noop_edit_preserves_both_empty_forms(self):
        for table in (None, []):
            with self.subTest(table=table):
                data = fixture(table)
                parsed = AnimBin.parse(data)
                parsed.anims[0].name = 'idle'
                parsed.anims[0].frame_rate = 24.0
                self.assertEqual(parsed.to_bytes(), data)

    def test_partial_count_is_rejected(self):
        for count in (1, 2, 3):
            with self.subTest(count=count):
                with self.assertRaises(ValueError):
                    AnimBin.parse(fixture() + bytes(count))


class AnimValidationTests(unittest.TestCase):
    @staticmethod
    def changed(data, offset, fmt, value):
        data = bytearray(data)
        struct.pack_into(fmt, data, offset, value)
        return bytes(data)

    def test_unknown_version_is_rejected(self):
        for version in (0, 3, 5, 999):
            with self.subTest(version=version):
                with self.assertRaisesRegex(ValueError, 'version'):
                    AnimBin.parse(self.changed(fixture(), 4, '<I', version))

    def test_header_totals_are_checked(self):
        for offset, value in ((8, 0), (8, 2), (12, 0), (12, 2), (16, 0), (16, 3)):
            with self.subTest(offset=offset, value=value):
                with self.assertRaisesRegex(ValueError, 'totals'):
                    AnimBin.parse(self.changed(fixture(), offset, '<I', value))

    def test_every_truncated_prefix_is_rejected(self):
        # 无尾表本身合法；只有前半段的任何截断必须拒绝。
        data = fixture()
        for cut in range(len(data)):
            with self.subTest(cut=cut):
                with self.assertRaises(ValueError):
                    AnimBin.parse(data[:cut])

    def test_truncated_nonempty_name_table_is_rejected(self):
        data = fixture([(789, 'sprite')])
        for cut in range(len(fixture()) + 1, len(data)):
            with self.subTest(cut=cut):
                with self.assertRaises(ValueError):
                    AnimBin.parse(data[:cut])

    def test_counts_are_bounded_by_remaining_bytes(self):
        # 动画、帧、事件、元素、名称条数和字符串长度均不能越过输入边界。
        data = fixture([(789, 'sprite')])
        frame = 24 + 4 + len('idle') + 1 + 4 + 4 + 4
        tail = len(fixture())
        counts = [20, 24, frame - 4, frame + 16, frame + 28, tail, tail + 8]
        for offset in counts:
            with self.subTest(offset=offset):
                with self.assertRaisesRegex(ValueError, 'bounds|Truncated'):
                    AnimBin.parse(self.changed(data, offset, '<I', 0xffffffff))

    def test_frame_rate_must_be_finite_and_positive(self):
        for rate in (0, -1, float('nan'), float('inf'), -float('inf')):
            with self.subTest(rate=rate):
                with self.assertRaises(ValueError):
                    AnimBin.parse(self.changed(fixture(), 37, '<f', rate))

    def test_nonfinite_geometry_is_rejected(self):
        frame = 45
        # 包围盒、六项矩阵及深度都不能含 NaN/Inf。
        offsets = [frame + i * 4 for i in range(4)]
        offsets += [frame + 32 + 12 + i * 4 for i in range(7)]
        for offset in offsets:
            with self.subTest(offset=offset):
                with self.assertRaisesRegex(ValueError, 'finite'):
                    AnimBin.parse(self.changed(fixture(), offset, '<f', float('nan')))

    def test_invalid_utf8_is_rejected_instead_of_replaced(self):
        data = bytearray(fixture())
        data[28] = 0xff
        with self.assertRaises(ValueError):
            AnimBin.parse(data)
        data = bytearray(fixture([(789, 'sprite')]))
        data[-1] = 0xff
        with self.assertRaises(ValueError):
            AnimBin.parse(data)

    def test_duplicate_name_hash_is_rejected_instead_of_collapsed(self):
        with self.assertRaisesRegex(ValueError, 'Duplicate'):
            AnimBin.parse(fixture([(789, 'sprite'), (789, 'other')]))

    def test_empty_animation_and_document_remain_valid(self):
        empty = b'ANIM' + struct.pack('<IIIII', 4, 0, 0, 0, 0)
        self.assertEqual(AnimBin.parse(empty).to_bytes(), empty)
        # 允许无帧动画，不把单纯空内容当成损坏。
        anim = empty[:-4] + struct.pack('<I', 1)
        anim += struct.pack('<I', 0) + struct.pack('<BIfI', 208, 123, 23.976, 0)
        self.assertEqual(AnimBin.parse(anim).to_bytes(), anim)


if __name__ == '__main__':
    unittest.main()
