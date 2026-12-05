"""ZIP 完整性及有限 PO 条目配对；全部使用合成输入，不依赖游戏。"""
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch
import warnings
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'code'))
import search_index


class SearchIndexTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def zip(self, entries):
        path = self.root / 'scripts.zip'
        with warnings.catch_warnings():
            warnings.filterwarnings('ignore', message='Duplicate name:')
            with zipfile.ZipFile(path, 'w', compression=zipfile.ZIP_STORED) as archive:
                for name, content in entries:
                    archive.writestr(name, content)
        return path

    def corrupt(self, path, index):
        with zipfile.ZipFile(path) as archive:
            member = archive.infolist()[index]
        data = bytearray(path.read_bytes())
        name_size, extra_size = struct.unpack_from('<HH', data, member.header_offset + 26)
        data[member.header_offset + 30 + name_size + extra_size] ^= 1
        path.write_bytes(data)

    def po(self, text, *, bom=False, crlf=False):
        path = self.root / 'names.po'
        if crlf:
            text = text.replace('\n', '\r\n')
        path.write_bytes(text.encode('utf-8-sig' if bom else 'utf-8'))
        return path

    @staticmethod
    def entry(name='TORCH', translation='火把'):
        return f'msgctxt "STRINGS.NAMES.{name}"\nmsgid "Original"\nmsgstr "{translation}"\n'

    def test_normal_zip_model_and_non_lua_entries(self):
        path = self.zip([('scripts/one.lua', 'prefab="a"\nbuild="b"\nbank="c"'),
                         ('scripts/two.lua', 'prefab="a"\nCreatePrefabSkin("s")\nbase_prefab="base"'),
                         ('ignored.txt', 'prefab="ignored"')])
        self.assertEqual(search_index.scan_scripts_zip(path),
                         {'prefab': {'a', 'base'}, 'build': {'b'}, 'bank': {'c'},
                          'skin': {'s'}, 'base_prefab': {'base'}})

    def test_crc_failure_after_good_member_aborts_whole_scan(self):
        path = self.zip([('scripts/good.lua', 'prefab="kept"'), ('scripts/bad.lua', 'prefab="lost"')])
        self.corrupt(path, 1)
        with self.assertRaisesRegex(ValueError, 'scripts/bad.lua') as error:
            search_index.scan_scripts_zip(path)
        self.assertIsInstance(error.exception.__cause__, zipfile.BadZipFile)

    def test_non_crc_member_read_failure_aborts_with_member_context(self):
        path = self.zip([('scripts/bad.lua', 'prefab="lost"')])
        for failure in (OSError('simulated read failure'), RuntimeError('password required'),
                        NotImplementedError('compression unavailable')):
            with self.subTest(error=type(failure).__name__):
                with patch.object(zipfile.ZipFile, 'read', side_effect=failure):
                    with self.assertRaisesRegex(ValueError, 'scripts/bad.lua') as error:
                        search_index.scan_scripts_zip(path)
                self.assertIs(error.exception.__cause__, failure)

    def test_same_named_members_each_contribute_names(self):
        path = self.zip([('scripts/duplicate.lua', 'prefab="first"'),
                         ('scripts/duplicate.lua', 'prefab="second"')])
        self.assertEqual(search_index.scan_scripts_zip(path)['prefab'], {'first', 'second'})

    def test_corrupt_earlier_duplicate_is_not_hidden_by_later_member(self):
        path = self.zip([('scripts/duplicate.lua', 'prefab="first"'),
                         ('scripts/duplicate.lua', 'prefab="second"')])
        self.corrupt(path, 0)
        with self.assertRaisesRegex(ValueError, 'scripts/duplicate.lua'):
            search_index.scan_scripts_zip(path)

    def test_empty_names_cannot_take_following_ui_translation(self):
        text = self.entry(translation='') + '\nmsgctxt "STRINGS.UI.CONTINUE"\nmsgid "Continue"\nmsgstr "继续"\n\n' + self.entry('AXE', '斧头')
        self.assertEqual(search_index.scan_po(self.po(text)), [('AXE', '斧头')])

    def test_order_duplicates_bom_crlf_and_comments_preserved(self):
        text = ('# msgctxt "STRINGS.NAMES.FAKE"\n# msgstr "fake"\n' +
                self.entry('TORCH', '火把') + '\n# translator comment\n' +
                self.entry('AXE', '斧头') + '\n' + self.entry('TORCH', '另一火把'))
        self.assertEqual(search_index.scan_po(self.po(text, bom=True, crlf=True)),
                         [('TORCH', '火把'), ('AXE', '斧头'), ('TORCH', '另一火把')])

    def test_adjacent_entries_without_blank_lines_do_not_cross_contexts(self):
        text = (self.entry(translation='') + 'msgctxt "STRINGS.UI.TEXT"\nmsgid "UI"\nmsgstr "UI text"\n' +
                self.entry('AXE', '斧头') + 'msgid "No context"\nmsgstr "ignored"\n' +
                self.entry('TORCH', '火把'))
        self.assertEqual(search_index.scan_po(self.po(text)), [('AXE', '斧头'), ('TORCH', '火把')])

    def test_multiline_header_and_ui_do_not_reject_supported_names(self):
        text = ('msgid ""\nmsgstr ""\n"Language: zh_CN\\n"\n"Content-Type: text/plain; charset=UTF-8\\n"\n\n'
                'msgctxt "STRINGS.UI.TEXT"\nmsgid "long"\n" source"\nmsgstr "long"\n" translation"\n\n' +
                self.entry())
        self.assertEqual(search_index.scan_po(self.po(text)), [('TORCH', '火把')])

    def test_non_names_plural_is_ignored_without_contaminating_names(self):
        text = ('msgctxt "STRINGS.UI.ITEMS"\nmsgid "item"\nmsgid_plural "items"\nmsgstr[0] "one"\nmsgstr[1] "many"\n\n' + self.entry())
        self.assertEqual(search_index.scan_po(self.po(text)), [('TORCH', '火把')])

    def test_minimal_pairs_empty_file_and_empty_translation(self):
        for text, expected in (('', []), ('# comment\n', []), (self.entry(translation=''), []),
                               ('msgctxt "STRINGS.NAMES.TORCH"\nmsgstr "Torch"\n', [('TORCH', 'Torch')])):
            with self.subTest(text=text):
                self.assertEqual(search_index.scan_po(self.po(text)), expected)

    def test_names_multiline_and_escapes_reject_instead_of_truncating(self):
        entries = [self.entry(translation='first') + '" second"\n',
                   self.entry(translation='') + '"continued"\n',
                   self.entry(translation=r'escaped\ntext'),
                   self.entry(translation=r'escaped\"quote'),
                   'msgctxt "STRINGS.NAMES.TORCH"\nmsgid "source"\n" continued"\nmsgstr "Torch"\n']
        for entry in entries:
            with self.subTest(entry=entry):
                with self.assertRaisesRegex(ValueError, 'NAMES entry'):
                    search_index.scan_po(self.po(self.entry('AXE', '斧头') + '\n' + entry))

    def test_unreliable_context_is_explicitly_rejected(self):
        for context in ('msgctxt "STRINGS.NAMES."\n"TORCH"',
                        'msgctxt "STRINGS."\n"NAMES.TORCH"',
                        'msgctxt ""\n"STRINGS.NAMES.TORCH"',
                        r'msgctxt "STRINGS.NAMES.TOR\x43H"',
                        'msgctxt"STRINGS.NAMES.TORCH"',
                        'msgctxt "STRINGS.NAMES.TORCH'):
            with self.subTest(context=context):
                with self.assertRaisesRegex(ValueError, 'PO context'):
                    search_index.scan_po(self.po(context + '\nmsgid "Torch"\nmsgstr "fire"\n'))

    def test_names_plural_duplicate_or_incomplete_fields_rejected(self):
        for body in ('msgid "one"\nmsgid_plural "many"\nmsgstr[0] "one"\nmsgstr[1] "many"\n',
                     'msgid "Torch"\nmsgstr "one"\nmsgstr "two"\n',
                     'msgid "Torch"\n', 'msgstr "partial" trailing\n'):
            with self.subTest(body=body):
                with self.assertRaises(ValueError):
                    search_index.scan_po(self.po('msgctxt "STRINGS.NAMES.TORCH"\n' + body))


if __name__ == '__main__':
    unittest.main()
