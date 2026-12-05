"""Offline regression tests for incomplete scans and sensitive error output."""
from contextlib import ExitStack, redirect_stdout
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import check_public as public
import lint_workflow as lint

SENTINEL = "synthetic-sensitive-value-never-log"


class PublicCheckTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(patch.object(public, "ROOT", self.root))
        self.stack.enter_context(patch.object(lint, "ROOT", self.root))
        self.write(".gitignore", "private/\noutput/\n")
        self.write("private.example/secrets.json", '{"service":{"api_key":"<key>"}}')
        self.write("public.txt", "ordinary public content")

    def write(self, rel, text):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def base_scan(self, samples=None):
        self.stack.enter_context(patch.object(public, "git", return_value=""))
        self.stack.enter_context(patch.object(public, "public_files", return_value=["public.txt"]))
        self.stack.enter_context(patch.object(public, "real_secrets", return_value=samples or []))
        self.stack.enter_context(patch.object(lint, "run", return_value=([], [])))

    def fails_without_values(self, main):
        output = io.StringIO()
        with redirect_stdout(output), self.assertRaises(SystemExit) as caught:
            main()
        self.assertEqual(caught.exception.code, 1)
        self.assertNotIn(SENTINEL, output.getvalue())
        self.assertNotIn("] 通过", output.getvalue())
        return output.getvalue()

    def test_git_failure_rejects_partial_stdout(self):
        result = subprocess.CompletedProcess([], 128, stdout="partial.txt\n", stderr=SENTINEL)
        with patch.object(lint.subprocess, "run", return_value=result):
            for helper in (lint.git, public.git):
                with self.subTest(helper=helper.__module__), self.assertRaises(lint.CheckError) as caught:
                    helper("ls-files")
                self.assertNotIn(SENTINEL, str(caught.exception))
                self.assertNotIn("partial.txt", str(caught.exception))

    def test_git_start_failure_is_fixed_diagnostic(self):
        with patch.object(lint.subprocess, "run", side_effect=OSError(SENTINEL)):
            self.fails_without_values(public.main)

    def test_main_exits_nonzero_on_git_error(self):
        result = subprocess.CompletedProcess([], 128, stdout="", stderr=SENTINEL)
        with patch.object(lint.subprocess, "run", return_value=result):
            self.fails_without_values(public.main)
            self.fails_without_values(lint.main)

    def test_invalid_utf8_document_does_not_become_empty(self):
        path = self.root / "broken.md"
        path.write_bytes(b"\xff\xfe\x00")
        with self.assertRaises(lint.CheckError):
            lint.read(path)

    def test_read_error_does_not_expose_os_message(self):
        with patch.object(Path, "read_text", side_effect=PermissionError(SENTINEL)):
            with self.assertRaises(lint.CheckError) as caught:
                lint.read(self.root / "broken.md")
        self.assertNotIn(SENTINEL, str(caught.exception))

    def test_unreadable_public_file_fails_even_without_secret_samples(self):
        self.base_scan()
        with patch.object(Path, "read_bytes", side_effect=PermissionError(SENTINEL)):
            self.fails_without_values(public.main)

    def test_file_disappearing_during_scan_fails(self):
        self.base_scan()
        (self.root / "public.txt").unlink()
        self.fails_without_values(public.main)

    def test_empty_public_inventory_is_not_success(self):
        self.base_scan()
        with patch.object(public, "public_files", return_value=[]):
            self.fails_without_values(public.main)

    def test_secret_match_fails_without_printing_value(self):
        self.base_scan([("synthetic field", SENTINEL)])
        self.write("public.txt", SENTINEL)
        text = self.fails_without_values(public.main)
        self.assertIn("synthetic field", text)

    def test_nonplaceholder_template_does_not_print_prefix(self):
        self.base_scan()
        self.write("private.example/secrets.json", '{"service":{"api_key":"' + SENTINEL + '"}}')
        text = self.fails_without_values(public.main)
        self.assertNotIn(SENTINEL[:4] + "***", text)

    def test_missing_template_fails(self):
        self.base_scan()
        (self.root / "private.example/secrets.json").unlink()
        self.fails_without_values(public.main)

    def test_invalid_and_duplicate_private_json_cannot_skip_coverage(self):
        self.write("private/paths.md", "# local paths\n")
        self.write("private.example/paths.md", "# placeholders\n")
        for data in ('{"secret":"' + SENTINEL + '",}', '{"key":1,"key":2}', '[]'):
            with self.subTest(data_kind=data[:1]):
                self.write("private/secrets.json", data)
                with self.assertRaises(lint.CheckError) as caught:
                    lint.check_template_coverage()
                self.assertNotIn(SENTINEL, str(caught.exception))

    def test_bom_json_supported(self):
        path = self.write("bom.json", '\ufeff{"key":"value"}')
        self.assertEqual(lint.read_json_object(path), {"key": "value"})

    def test_binary_files_can_be_scanned_without_utf8_decoding(self):
        self.base_scan()
        (self.root / "public.txt").write_bytes(b"\xff\x00\x01")
        problems, notes = public.run_checks()
        self.assertEqual(problems, [])
        self.assertTrue(any("1 个公开文件" in n for n in notes))

    def test_success_without_private_samples_states_limit(self):
        self.base_scan()
        output = io.StringIO()
        with redirect_stdout(output):
            public.main()
        self.assertIn("通过", output.getvalue())
        self.assertIn("没有可用的私有敏感样本", output.getvalue())

    def test_recursive_inventory_includes_submodule_untracked_files(self):
        self.write(".gitmodules", '[submodule "sub"]\n path = sub\n')
        self.write("sub/.git", "gitdir: fixture-only\n")
        self.write("sub/tracked.md", "tracked")
        self.write("sub/含 空格.md", "new")
        def fake_git(repo, *args):
            if args[0] == "config":
                return "submodule.sub.path\nsub\0"
            if repo == self.root:
                return "" if "--others" in args else ".gitmodules\0public.txt\0sub\0"
            return "含 空格.md\0" if "--others" in args else "tracked.md\0"
        with patch.object(lint, "checked_git", side_effect=fake_git):
            self.assertEqual(set(lint.public_files(True)),
                             {".gitmodules", "public.txt", "sub/tracked.md", "sub/含 空格.md"})

    def test_submodule_git_failure_is_not_ignored(self):
        self.write(".gitmodules", '[submodule "sub"]\n path = sub\n')
        self.write("sub/.git", "gitdir: fixture-only\n")
        def fake_git(repo, *args):
            if args[0] == "config":
                return "submodule.sub.path\nsub\0"
            if repo == self.root:
                return "" if "--others" in args else ".gitmodules\0sub\0"
            raise lint.CheckError("Git 检查失败")
        with patch.object(lint, "checked_git", side_effect=fake_git), self.assertRaises(lint.CheckError):
            lint.public_files(True)

    def test_gitmodules_quotes_comments_and_escaped_paths(self):
        self.write(".gitmodules", '[submodule "quoted"]\n path = "sub space" # comment\n'
                   '[submodule "escaped"]\n path = "quote\\\"name"\n')
        self.assertEqual(lint.submodule_paths(), ["sub space", 'quote"name'])

    def test_malformed_gitmodules_is_not_an_empty_inventory(self):
        self.write(".gitmodules", '[submodule "broken"\n path = sub\n')
        with self.assertRaises(lint.CheckError):
            lint.submodule_paths()

    def test_stat_permission_error_is_not_treated_as_missing(self):
        with patch.object(Path, "stat", side_effect=PermissionError(SENTINEL)):
            with self.assertRaises(lint.CheckError) as caught:
                lint.file_stat(self.root / "public.txt")
        self.assertNotIn(SENTINEL, str(caught.exception))


if __name__ == "__main__":
    unittest.main()
