"""Resource-name CLI: independently constructed PO text and ZIP entries."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile

TOOL = Path(__file__).resolve().parents[1] / 'tools' / 'search_names.py'


class SearchNamesTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def run_cli(self, *args):
        return subprocess.run([sys.executable, '-B', str(TOOL), *map(str, args)],
                              capture_output=True, timeout=10, cwd=self.root)

    def test_po_default_output_preserves_pairs_order_unicode_and_duplicates(self):
        src = self.root / 'names.po'
        pairs = [('TORCH', '火把'), ('AXE', '斧头'), ('TORCH', '另一火把')]
        src.write_text('\n\n'.join(f'msgctxt "STRINGS.NAMES.{key}"\n'
                                  f'msgid "Original"\nmsgstr "{value}"'
                                  for key, value in pairs), encoding='utf-8')
        result = self.run_cli(src)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(src.with_suffix('.names.json').read_text(encoding='utf-8')),
                         [list(pair) for pair in pairs])
        self.assertIn(b'names: 3', result.stdout)

    def test_empty_po_and_explicit_output(self):
        src, out = self.root / 'empty.PO', self.root / 'chosen.json'
        src.write_text('# no STRINGS.NAMES entries\n', encoding='utf-8')
        result = self.run_cli(src, out)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(out.read_text(encoding='utf-8')), [])

    def test_zip_model_and_sorted_unique_names_remain_unchanged(self):
        src = self.root / 'scripts.ZIP'
        with zipfile.ZipFile(src, 'w') as archive:
            archive.writestr('scripts/one.lua', 'prefab="z"\nprefab="a"\nbuild="body"\nbank="idle"')
            archive.writestr('scripts/two.lua', 'prefab="a"\nCreatePrefabSkin("skin")\nbase_prefab="base"')
            archive.writestr('not-lua.txt', 'prefab="ignored"')
        result = self.run_cli(src)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(src.with_suffix('.names.json').read_text(encoding='utf-8')),
                         # Existing regex also sees the suffix in base_prefab; keep its model.
                         {'prefab': ['a', 'base', 'z'], 'build': ['body'], 'bank': ['idle'],
                          'skin': ['skin'], 'base_prefab': ['base']})

    def test_invalid_cli_and_input_leave_existing_output_unchanged(self):
        out = self.root / 'keep.json'
        out.write_bytes(b'keep')
        invalid = self.root / 'notzip.zip'
        invalid.write_bytes(b'not a zip')
        unsupported = self.root / 'source.lua'
        unsupported.write_text('prefab="a"', encoding='utf-8')
        for args in ((), (self.root / 'missing.po', out), (invalid, out),
                     (unsupported, out), (unsupported, out, '--unknown')):
            with self.subTest(args=args):
                result = self.run_cli(*args)
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn(b'Traceback', result.stderr)
                self.assertEqual(out.read_bytes(), b'keep')


if __name__ == '__main__':
    unittest.main()
