"""Offline image ownership checks; never invoke Codex, an account, or image generation."""
import base64
import contextlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backends import codex
from backends.common import BackendError, Context

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVQIHWP4z8DwHwAFgAI/ScLttAAAAABJRU5ErkJggg==")


class ImageDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.shared = self.root / "shared-cache"
        self.shared.mkdir()
        self.ctx = Context(agent="painter", prompt="synthetic task", out_dir=self.root / "out")
        self.run_dirs = []
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(patch.object(self.ctx, "run_dir", side_effect=self.new_run))
        self.stack.enter_context(patch.object(codex, "_image_lock", return_value=contextlib.nullcontext()))
        self.cfg = {"generated_images_dir": str(self.shared)}

    def new_run(self, backend):
        run = self.root / f"run-{len(self.run_dirs)}"
        run.mkdir()
        self.run_dirs.append(run)
        return run

    def image_target(self, run):
        delivery, = run.glob("image_delivery_*")
        return delivery / "image.png"

    def invoke(self, action=None, reply="synthetic reply"):
        def fake_run(cfg, ctx, prompt, sandbox, backend, *, run_dir):
            self.assertEqual(backend, "codex_image")
            target = self.image_target(run_dir)
            self.assertIn(str(target.resolve()), prompt)
            self.assertIn("Do not search a shared image directory", prompt)
            self.assertFalse(target.exists())
            if action:
                action(target, run_dir)
            return run_dir, reply, None
        with patch.object(codex, "_run", side_effect=fake_run):
            return codex.run_image(self.cfg, self.ctx)

    def test_other_sessions_new_image_is_never_delivered(self):
        unrelated = self.shared / "other-session.png"
        def action(target, run):
            unrelated.write_bytes(PNG)
        with self.assertRaises(BackendError):
            self.invoke(action, reply=f"I generated nothing. Another file is {unrelated}")
        self.assertEqual(unrelated.read_bytes(), PNG)
        self.assertFalse(self.ctx.out_dir.exists())

    def test_reference_or_run_root_image_is_not_a_delivery(self):
        reference = self.root / "reference.png"
        reference.write_bytes(PNG)
        self.ctx.images = [str(reference)]
        with self.assertRaises(BackendError):
            self.invoke(lambda target, run: (run / "unrelated.png").write_bytes(PNG))
        self.assertEqual(reference.read_bytes(), PNG)
        self.assertFalse(self.ctx.out_dir.exists())

    def test_only_explicit_delivery_is_returned_not_shared_images(self):
        self.shared.joinpath("other.png").write_bytes(PNG + b"unrelated")
        def action(target, run):
            target.write_bytes(PNG)
            os.utime(target, (1, 1))  # ownership must not depend on clock/mtime
            (run / "another.png").write_bytes(PNG + b"not delivered")
        result = self.invoke(action)
        self.assertEqual(len(result["files"]), 1)
        self.assertEqual(Path(result["files"][0]).read_bytes(), PNG)
        self.assertEqual(result["run_dir"], str(self.run_dirs[0]))

    def test_missing_empty_non_png_or_directory_delivery_fails(self):
        for action in (lambda path, run: None,
                       lambda path, run: path.write_bytes(b""),
                       lambda path, run: path.write_bytes(b"not a png"),
                       lambda path, run: path.mkdir()):
            with self.subTest(action=action), self.assertRaises(BackendError):
                self.invoke(action)
        self.assertFalse(self.ctx.out_dir.exists())

    def test_two_runs_have_distinct_empty_delivery_directories(self):
        targets = []
        def action(target, run):
            targets.append(target)
            target.write_bytes(PNG)
        first = self.invoke(action)
        second = self.invoke(action)
        self.assertNotEqual(targets[0].parent.name, targets[1].parent.name)
        self.assertNotEqual(first["files"], second["files"])
        self.assertTrue(all(Path(p).is_file() for p in first["files"] + second["files"]))

    def test_delivery_symlink_or_reparse_point_is_rejected(self):
        def action(target, run):
            target.write_bytes(PNG)
        # The check must reject the attribute on both the file and its parent.
        original = Path.lstat
        for relative in ("file", "directory"):
            with self.subTest(relative=relative):
                def fake_stat(path, *args, **kwargs):
                    info = original(path, *args, **kwargs)
                    if (relative == "file" and path.name == "image.png"
                            or relative == "directory" and path.name.startswith("image_delivery_")):
                        from types import SimpleNamespace
                        return SimpleNamespace(st_mode=info.st_mode, st_size=info.st_size,
                                               st_nlink=1, st_file_attributes=0x400)
                    return info
                with patch.object(Path, "lstat", fake_stat), self.assertRaises(BackendError):
                    self.invoke(action)
        self.assertFalse(self.ctx.out_dir.exists())

    def test_hardlink_to_shared_file_is_rejected(self):
        source = self.shared / "other.png"
        source.write_bytes(PNG)
        with self.assertRaises(BackendError):
            self.invoke(lambda path, run: os.link(source, path))
        self.assertEqual(source.read_bytes(), PNG)

    def test_dry_run_has_explicit_delivery_but_runs_no_cli(self):
        self.ctx.dry_run = True
        self.ctx.transparent = True
        self.ctx.images = [str(self.root / "reference.png")]
        with patch.object(codex, "_exe", return_value="fake-codex"), \
                patch.object(codex.subprocess, "run") as execute:
            result = codex.run_image(self.cfg, self.ctx)
        execute.assert_not_called()
        self.assertIn("Delivery requirements:", result["stdin"])
        self.assertIn("TRANSPARENT", result["stdin"])
        self.assertIn("--image=", " ".join(result["dry_run"]))
        self.assertFalse(self.ctx.out_dir.exists())

    def test_nonzero_cli_with_reply_and_image_still_fails(self):
        def fake_process(command, **kwargs):
            run = Path(kwargs["cwd"])
            self.image_target(run).write_bytes(PNG)
            (run / "last_message.txt").write_text("partial reply", encoding="utf-8")
            return subprocess.CompletedProcess(command, 9, "", "synthetic failure")
        with patch.object(codex, "_exe", return_value="fake-codex"), \
                patch.object(codex.subprocess, "run", side_effect=fake_process), \
                self.assertRaises(BackendError):
            codex.run_image(self.cfg, self.ctx)
        self.assertFalse(self.ctx.out_dir.exists())

    def test_text_backend_contract_is_unchanged(self):
        def fake_process(command, **kwargs):
            (Path(kwargs["cwd"]) / "last_message.txt").write_text("text answer", encoding="utf-8")
            return subprocess.CompletedProcess(command, 0, "", "")
        with patch.object(codex, "_exe", return_value="fake-codex"), \
                patch.object(codex.subprocess, "run", side_effect=fake_process):
            result = codex.run_text({}, self.ctx)
        self.assertEqual(result["text"], "text answer")


if __name__ == "__main__":
    unittest.main()
