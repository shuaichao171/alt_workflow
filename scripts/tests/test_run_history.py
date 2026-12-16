"""只在隔离目录中测试子代理的运行记录轮换，不启动任何后端程序。"""
import contextlib
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backends import codex, common, run_history


class RunHistoryTests(unittest.TestCase):
    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.output = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        stack.enter_context(patch.object(common, "OUTPUT_DIR", self.output))
        stack.enter_context(patch.dict(os.environ, ALTWF_KEEP_RUNS="0"))
        self.errors = stack.enter_context(contextlib.redirect_stderr(io.StringIO()))
        self.ctx = common.Context("painter", "synthetic")
        self.runs = self.output / "_runs"

    def run_text(self):
        def process(command, **kwargs):
            (kwargs["cwd"] / "last_message.txt").write_text("ok")
            return subprocess.CompletedProcess(command, 0, "", "")

        with patch.object(codex, "_exe", return_value="fake"), patch.object(
                codex.subprocess, "run", side_effect=process):
            return Path(codex.run_text({}, self.ctx)["run_dir"])

    def test_zero_only_removes_completed_runs(self):
        active = self.ctx.run_dir("codex_text")
        legacy = self.runs / "0000_unrelated"
        legacy.mkdir()
        only = legacy / "keep"
        only.write_text("keep")
        old = self.run_text()
        self.assertTrue((old / run_history.MARKER).is_file())
        new = self.run_text()
        self.assertFalse(old.exists())
        self.assertTrue(new.is_dir())
        self.assertTrue(active.is_dir())
        self.assertEqual(only.read_text(), "keep")

    def test_changed_or_extra_content_is_retained(self):
        changed = self.run_text()
        (changed / "last_message.txt").write_text("user edits")
        extra = self.run_text()
        (extra / "extra.txt").write_text("mine")
        self.run_text()
        self.assertEqual((changed / "last_message.txt").read_text(), "user edits")
        self.assertEqual((extra / "extra.txt").read_text(), "mine")
        self.assertIn(str(changed), self.errors.getvalue())
        self.assertIn(str(extra), self.errors.getvalue())

    def test_unknown_files_at_completion_are_not_adopted(self):
        old = self.ctx.run_dir("codex_image")
        (old / "reference.png").write_bytes(b"mine")
        self.ctx.finish_run(old)
        self.run_text()
        self.assertFalse((old / run_history.MARKER).exists())
        self.assertEqual((old / "reference.png").read_bytes(), b"mine")

    def test_dry_run_disabled_and_positive_retention(self):
        old = self.run_text()
        common.Context("dry", "", dry_run=True).run_dir("codex_text")
        self.assertTrue(old.exists())
        with patch.dict(os.environ, ALTWF_KEEP_RUNS="-1"):
            latest = self.run_text()
            self.assertTrue(old.exists())
        with patch.dict(os.environ, ALTWF_KEEP_RUNS="1"):
            self.ctx.run_dir("codex_image")
            self.assertFalse(old.exists())
            self.assertTrue(latest.exists())

    def test_delivery_removed_only_after_copy_and_completion(self):
        run = self.ctx.run_dir("codex_image")
        target, _ = codex._image_delivery(run)
        target.write_bytes(b"image")
        self.run_text()
        self.assertTrue(target.is_file())
        self.ctx.finish_run(run)
        self.run_text()
        self.assertFalse(run.exists())

    def test_invalid_marker_and_reparse_point_are_not_followed(self):
        old = self.run_text()
        marker = old / run_history.MARKER
        marker.write_text('{"entries":{"../unrelated":[]}}')
        self.run_text()
        self.assertTrue(old.exists())
        current = self.run_text()
        original = Path.lstat

        def reparse(path, *args, **kwargs):
            info = original(path, *args, **kwargs)
            if path == current / "last_message.txt":
                from types import SimpleNamespace
                return SimpleNamespace(st_mode=info.st_mode, st_file_attributes=0x400)
            return info

        with patch.object(Path, "lstat", reparse):
            self.run_text()
        self.assertEqual((current / "last_message.txt").read_text(), "ok")
        self.assertIn(str(current), self.errors.getvalue())

    def test_permission_failure_visible_and_retryable(self):
        old = self.run_text()
        with patch.object(Path, "unlink", side_effect=PermissionError("busy")):
            self.run_text()
        self.assertIn(str(old), self.errors.getvalue())
        self.assertIn("busy", self.errors.getvalue())
        self.assertTrue(old.exists())
        self.run_text()
        self.assertFalse(old.exists())

    def test_same_agent_name_cannot_escape_or_reuse_directory(self):
        self.ctx.agent = "../not/a/path"
        old = self.ctx.run_dir("codex_text")
        new = self.ctx.run_dir("codex_text")
        self.assertNotEqual(old, new)
        self.assertEqual(old.parent, self.runs)
        self.assertEqual(new.parent, self.runs)

    def test_replaced_directory_and_new_file_during_cleanup_are_preserved(self):
        old = self.run_text()
        moved = self.output / "moved"
        old.rename(moved)
        old.mkdir()
        for file in moved.iterdir():
            file.rename(old / file.name)
        self.run_text()
        self.assertTrue((old / "last_message.txt").exists())
        self.assertIn("归属或内容已改变", self.errors.getvalue())
        previous = self.run_text()
        original = Path.unlink

        def inject(path, *args, **kwargs):
            if path == previous / run_history.MARKER:
                (previous / "late.txt").write_text("keep")
            return original(path, *args, **kwargs)

        with patch.object(Path, "unlink", inject):
            self.run_text()
        self.assertEqual((previous / "late.txt").read_text(), "keep")
        self.assertIn(str(previous), self.errors.getvalue())


if __name__ == "__main__":
    unittest.main()
