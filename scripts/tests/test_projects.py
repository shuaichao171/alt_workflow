"""只在临时目录中模拟登记、缺失工程与误暂存。"""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import lint_workflow as lint
import projects


class ProjectTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.index = self.root / "projects/INDEX.md"
        self.index.parent.mkdir()
        self.register("film_01")
        self.local = self.root / "projects/film_01"

    def register(self, *names):
        header = "| 工程 ID | 工程名称 | 何时启用 | 不自动启用 |\n| --- | --- | --- | --- |\n"
        rows = (f"| `{name}` | 视频 | 续作 | 科普问答 |\n" for name in names)
        self.index.write_text(header + "".join(rows), encoding="utf-8-sig")

    def test_registry_requires_no_local_project(self):
        self.assertEqual(projects.registry(self.root), {"film_01": "视频"})
        with self.assertRaisesRegex(ValueError, "本机缺少"):
            projects.check_entry(self.root, "film_01")
        self.assertFalse(self.local.exists())

    def test_reject_invalid_or_duplicate_names(self):
        for names in [("a", "a"), ("../b",), ("a/b",), ("com1",), ("_template",), ("",)]:
            with self.subTest(names=names), self.assertRaises(ValueError):
                self.register(*names)
                projects.registry(self.root)

    def test_missing_and_empty_entry_then_valid(self):
        self.local.mkdir()
        (self.local / "AGENTS.md").write_text("rules", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "README"):
            projects.check_entry(self.root, "film_01")
        (self.local / "README.md").write_text(" ", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "为空"):
            projects.check_entry(self.root, "film_01")
        (self.local / "README.md").write_text("start", encoding="utf-8")
        (self.local / "run.py").write_text("raise RuntimeError", encoding="utf-8")
        self.assertEqual(projects.check_entry(self.root, "film_01"), "projects/film_01")
        with self.assertRaisesRegex(ValueError, "未登记"):
            projects.check_entry(self.root, "../film_01")

    def test_never_scan_exposed_workspaces(self):
        for tracked, others in [("projects/film_01/private/paths.md\0", ""),
                                ("", "projects/film_01/raw.mp4\0"),
                                ("projects/film_01\0", "")]:
            with self.subTest(tracked=tracked), patch.object(lint, "checked_git", side_effect=[tracked, others]):
                with patch.object(lint, "file_stat", side_effect=AssertionError("read before check")):
                    with self.assertRaisesRegex(lint.CheckError, "本机工程"):
                        lint.public_files(root=self.root)

    def test_only_index_and_template_in_parent_repo(self):
        template = self.root / "projects/_template/AGENTS.md"
        template.parent.mkdir()
        template.write_text("template", encoding="utf-8")
        files = ["projects/INDEX.md", "projects/_template/AGENTS.md"]
        with patch.object(lint, "checked_git", side_effect=["\0".join(files), ""]):
            self.assertEqual(lint.public_files(root=self.root), files)


if __name__ == "__main__":
    unittest.main()
