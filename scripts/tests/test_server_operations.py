"""推送隔离、互斥与只读命令状态回归；所有目标均为 temp/mock，绝不使用 SSH。"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest import mock


SPEC = importlib.util.spec_from_file_location("server_operations", Path(__file__).resolve().parents[1] / "server.py")
server = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(server)


def shell_exe():
    shell = shutil.which("sh")
    if shell:
        return shell
    git = shutil.which("git")
    if git and os.name == "nt":
        path = Path(git).resolve().parents[1] / "usr/bin/sh.exe"
        if path.is_file():
            return str(path)
    return None


def posix(path):
    text = Path(path).resolve().as_posix()
    return "/" + text[0].lower() + text[2:] if os.name == "nt" and text[1:2] == ":" else text


def completed(code=0, stdout="", stderr=""):
    return subprocess.CompletedProcess([], code, stdout, stderr)


class CommandStatusTests(unittest.TestCase):
    def test_health_rejects_http_errors_redirects_and_missing_status(self):
        args = SimpleNamespace(server="fake", port=8787, path="/health", timeout=5)
        cases = [(0, "healthy\n200", 0), (0, "\n204", 0), (0, "redirect\n302", 1),
                 (0, "unauthorized\n401", 1), (0, "error\n503", 1), (0, "no status", 1),
                 (0, "\n000", 1), (7, "\n000", 1)]
        with mock.patch.object(server, "load_server", return_value=("fake", {})):
            for code, output, expected in cases:
                with self.subTest(output=output), contextlib.redirect_stdout(io.StringIO()), \
                        mock.patch.object(server, "remote", return_value=completed(code, output)) as remote:
                    self.assertEqual(server.cmd_health(args), expected)
                    self.assertIn("%{http_code}", remote.call_args.args[1])

    def test_health_preserves_body_for_http_diagnostics(self):
        output = io.StringIO()
        with mock.patch.object(server, "load_server", return_value=("fake", {})), \
                mock.patch.object(server, "remote", return_value=completed(0, "synthetic failure body\n503")), \
                contextlib.redirect_stdout(output):
            self.assertEqual(server.cmd_health(SimpleNamespace(server="fake", port=80, path="/", timeout=5)), 1)
        self.assertIn("synthetic failure body", output.getvalue())
        self.assertIn("HTTP 503", output.getvalue())

    def test_logs_keep_tail_and_since_without_masking_docker_failure(self):
        args = SimpleNamespace(server="fake", tail=10, since="5m", container="example")
        with mock.patch.object(server, "load_server", return_value=("fake", {})), \
                mock.patch.object(server, "remote", return_value=completed(17, "", "docker failed")) as remote, \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(server.cmd_logs(args), 1)
        command = remote.call_args.args[1]
        self.assertNotIn("|", command)
        self.assertEqual(shlex.split(command), ["docker", "logs", "--tail", "10", "--since", "5m", "--", "example"])


class PushCommandTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="push-command-test-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.src = self.root / "app"
        self.src.mkdir()
        self.plan = server.push_paths("app", "src", local_tmp=self.root)
        self.args = SimpleNamespace(server="fake", src=str(self.src), dest="/srv/test/app", exclude=[],
                                    name="", stamp="src", yes=True, allow_shallow_dest=False)

    def test_identical_names_get_unique_paths_and_stamp_cannot_escape(self):
        plans = [server.push_paths("app", "../../src", local_tmp=self.root) for _ in range(2)]
        for field in ("local_root", "tarball", "remote_root", "remote_tarball", "staging", "snapshot"):
            self.assertNotEqual(plans[0][field], plans[1][field])
            self.assertTrue(all(plan["run_id"] in str(plan[field]) for plan in plans))
        self.assertTrue(all(plan["tarball"].parent == plan["local_root"] for plan in plans))

    def test_dry_run_does_not_connect_or_create_paths(self):
        self.args.yes = False
        with mock.patch.object(server, "load_server", return_value=("fake", {})), \
                mock.patch.object(server, "push_paths", return_value=self.plan), \
                mock.patch.object(server, "remote") as remote, mock.patch.object(server, "run") as run, \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(server.cmd_push(self.args), 0)
            remote.assert_not_called()
            run.assert_not_called()
        self.assertFalse(self.plan["local_root"].exists())

    def test_scp_failure_cleans_only_own_paths(self):
        sentinel = self.root / "other-task"
        sentinel.mkdir()
        (sentinel / "keep").write_bytes(b"keep")
        def run(command):
            if command[0] == "tar":
                self.plan["tarball"].write_bytes(b"synthetic package")
                return completed()
            return completed(1, stderr="synthetic scp failure")
        with mock.patch.object(server, "load_server", return_value=("fake", {"ssh_alias": "fake"})), \
                mock.patch.object(server, "push_paths", return_value=self.plan), \
                mock.patch.object(server, "remote", return_value=completed()) as remote, \
                mock.patch.object(server, "run", side_effect=run), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(server.cmd_push(self.args), 1)
        self.assertEqual(remote.call_count, 2)
        self.assertEqual(remote.call_args.args[1], server.build_push_cleanup(self.plan))
        self.assertFalse(self.plan["local_root"].exists())
        self.assertEqual((sentinel / "keep").read_bytes(), b"keep")

    def test_failed_cleanup_cannot_turn_success_into_pass(self):
        def run(command):
            if command[0] == "tar":
                self.plan["tarball"].write_bytes(b"synthetic package")
            return completed()
        with mock.patch.object(server, "load_server", return_value=("fake", {"ssh_alias": "fake"})), \
                mock.patch.object(server, "push_paths", return_value=self.plan), \
                mock.patch.object(server, "remote", side_effect=[completed(), completed(), completed(1)]), \
                mock.patch.object(server, "run", side_effect=run), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(server.cmd_push(self.args), 1)
        self.assertFalse(self.plan["local_root"].exists())

    def test_failed_prepare_does_not_clean_unconfirmed_remote_owner(self):
        def run(command):
            self.plan["tarball"].write_bytes(b"synthetic package")
            return completed()
        with mock.patch.object(server, "load_server", return_value=("fake", {"ssh_alias": "fake"})), \
                mock.patch.object(server, "push_paths", return_value=self.plan), \
                mock.patch.object(server, "remote", return_value=completed(1)) as remote, \
                mock.patch.object(server, "run", side_effect=run), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(server.cmd_push(self.args), 1)
        self.assertEqual(remote.call_count, 1)
        self.assertFalse(self.plan["local_root"].exists())

    def test_local_cleanup_rejects_escape(self):
        self.plan["local_root"] = self.src
        with mock.patch.object(server.shutil, "rmtree") as remove, self.assertRaises(ValueError):
            server.cleanup_push_local(self.plan)
        remove.assert_not_called()
        self.assertTrue(self.src.is_dir())

    def test_local_cleanup_keeps_foreign_files_and_reports_residue(self):
        root = self.plan["local_root"]
        root.mkdir()
        self.plan["tarball"].write_bytes(b"package")
        other = root / "foreign"
        other.mkdir()
        (other / "keep").write_bytes(b"preserve")
        with self.assertRaisesRegex(OSError, "已保留"):
            server.cleanup_push_local(self.plan)
        self.assertFalse(self.plan["tarball"].exists())
        self.assertEqual((other / "keep").read_bytes(), b"preserve")

    def test_local_cleanup_is_idempotent_and_detects_failed_unlink(self):
        self.plan["local_root"].mkdir()
        self.plan["tarball"].write_bytes(b"package")
        with mock.patch.object(Path, "unlink"), self.assertRaises(OSError):
            server.cleanup_push_local(self.plan)
        self.assertTrue(self.plan["tarball"].exists())
        server.cleanup_push_local(self.plan)
        server.cleanup_push_local(self.plan)
        self.assertFalse(self.plan["local_root"].exists())

    def test_local_cleanup_rejects_wrong_tarball_or_directory(self):
        self.plan["local_root"].mkdir()
        other = self.plan["local_root"] / "other.tgz"
        other.write_bytes(b"preserve")
        with self.assertRaises(ValueError):
            server.cleanup_push_local(dict(self.plan, tarball=other))
        self.plan["tarball"].mkdir()
        with self.assertRaises(ValueError):
            server.cleanup_push_local(self.plan)
        self.assertTrue(self.plan["tarball"].is_dir())
        self.assertEqual(other.read_bytes(), b"preserve")

    def test_remote_cleanup_rejects_paths_outside_run(self):
        for field in ("remote_root", "remote_tarball", "snapshot", "staging"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                server.build_push_cleanup(dict(self.plan, **{field: "/tmp/unrelated"}))

    @unittest.skipUnless(os.name == "nt", "Windows junction test")
    def test_local_cleanup_rejects_junction_even_with_same_resolved_parent(self):
        result = subprocess.run(["cmd", "/d", "/c", "mklink", "/J", str(self.plan["local_root"]), str(self.src)],
                                capture_output=True, timeout=10)
        if result.returncode:
            self.skipTest("本机不允许 junction")
        try:
            with self.assertRaises(ValueError):
                server.cleanup_push_local(self.plan)
            self.assertTrue(self.src.is_dir())
        finally:
            self.plan["local_root"].rmdir()


@unittest.skipUnless(shell_exe(), "需要已安装的 POSIX sh/coreutils，不自动安装")
class PushFilesystemTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="push-filesystem-test-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.remote = self.root / "remote"
        self.remote.mkdir()
        self.dest = self.root / "target"
        self.dest.mkdir()
        (self.dest / "version.txt").write_text("before", encoding="utf-8")
        (self.dest / ".env").write_text("synthetic server setting", encoding="utf-8")
        self.src = self.root / "source"
        self.src.mkdir()
        (self.src / "version.txt").write_text("after", encoding="utf-8")
        self.shell = shell_exe()
        self.env = os.environ.copy()
        self.env["PATH"] = str(Path(self.shell).parent) + os.pathsep + self.env.get("PATH", "")
        self.env["MSYS2_ARG_CONV_EXCL"] = "*"
        self.copy = 'rsync() { cp -- "$S/version.txt" "$D/version.txt"; }\n'
        self.processes = []
        self.addCleanup(self.stop_processes)

    def stop_processes(self):
        for proc in self.processes:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(10)
            for stream in (proc.stdout, proc.stderr):
                if stream:
                    stream.close()

    def body(self, command):
        return shlex.split(command)[2]

    def execute(self, command, prelude=""):
        return subprocess.run([self.shell, "-c", prelude + self.body(command)], cwd=self.root,
                              env=self.env, capture_output=True, text=True, encoding="utf-8", timeout=20)

    def spawn(self, command, prelude):
        proc = subprocess.Popen([self.shell, "-c", prelude + self.body(command)], cwd=self.root,
                                env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, encoding="utf-8")
        self.processes.append(proc)
        return proc

    def wait_file(self, path):
        limit = time.monotonic() + 10
        while not path.exists() and time.monotonic() < limit:
            time.sleep(0.02)
        self.assertTrue(path.exists(), f"fake command did not reach gate: {path.name}")

    def prepare(self):
        plan = server.push_paths("app", "src", local_tmp=self.root, remote_tmp=posix(self.remote))
        result = self.execute(server.build_push_prepare(plan))
        self.assertEqual(result.returncode, 0, result.stderr)
        command = "tar czf " + shlex.quote(plan["remote_tarball"]) + " -C " + shlex.quote(posix(self.src)) + " ."
        result = subprocess.run([self.shell, "-c", command], env=self.env, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        return plan

    def physical(self, plan):
        return self.remote / Path(plan["remote_root"]).name

    def apply(self, plan, *, rollback=False, dest=None):
        return server.build_push_apply(plan, posix(dest or self.dest), list(server.DEFAULT_EXCLUDES), rollback=rollback)

    def blocking_copy(self, entered, release):
        return ('rsync() { touch -- ' + shlex.quote(posix(entered)) + '; while [ ! -f '
                + shlex.quote(posix(release)) + ' ]; do sleep 0.05; done; '
                + 'cp -- "$S/version.txt" "$D/version.txt"; }\n')

    def test_success_and_rollback_keep_snapshot_and_release_lock(self):
        plan = self.prepare()
        self.assertEqual(self.execute(self.apply(plan), self.copy).returncode, 0)
        self.assertEqual((self.dest / "version.txt").read_text(), "after")
        self.assertFalse(Path(str(self.dest) + ".altwf-push-lock").exists())
        self.assertEqual(self.execute(server.build_push_cleanup(plan)).returncode, 0)
        root = self.physical(plan)
        self.assertTrue((root / "snapshot.ready").is_file())
        self.assertFalse((root / Path(plan["remote_tarball"]).name).exists())
        self.assertFalse((root / "applying").exists())
        self.assertEqual(self.execute(self.apply(plan, rollback=True), self.copy).returncode, 0)
        self.assertEqual((self.dest / "version.txt").read_text(), "before")
        self.assertEqual((self.dest / ".env").read_text(), "synthetic server setting")

    def test_same_target_is_locked_and_cleanup_cannot_delete_active_stage(self):
        first, second = self.prepare(), self.prepare()
        entered, release = self.root / "entered", self.root / "release"
        proc = self.spawn(self.apply(first), self.blocking_copy(entered, release))
        try:
            self.wait_file(entered)
            conflict = self.execute(self.apply(second), self.copy)
            self.assertEqual(conflict.returncode, 75, conflict.stderr)
            active_root = self.physical(first)
            self.assertNotEqual(self.execute(server.build_push_cleanup(first)).returncode, 0)
            self.assertTrue((active_root / Path(first["staging"]).name / "version.txt").exists())
            self.assertEqual(self.execute(server.build_push_cleanup(second)).returncode, 0)
            self.assertFalse(self.physical(second).exists())
        finally:
            release.touch()
        stdout, stderr = proc.communicate(timeout=10)
        self.assertEqual(proc.returncode, 0, stdout + stderr)

    def test_different_target_with_same_name_runs_while_first_is_locked(self):
        first, second = self.prepare(), self.prepare()
        other = self.root / "other-target"
        other.mkdir()
        (other / "version.txt").write_text("old", encoding="utf-8")
        entered, release = self.root / "entered", self.root / "release"
        proc = self.spawn(self.apply(first), self.blocking_copy(entered, release))
        try:
            self.wait_file(entered)
            result = self.execute(self.apply(second, dest=other), self.copy)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual((other / "version.txt").read_text(), "after")
        finally:
            release.touch()
        proc.communicate(timeout=10)
        self.assertEqual(proc.returncode, 0)

    def test_failed_sync_releases_lock_and_retains_completed_snapshot(self):
        plan = self.prepare()
        result = self.execute(self.apply(plan), 'rsync() { return 17; }\n')
        self.assertEqual(result.returncode, 17, result.stderr)
        self.assertFalse(Path(str(self.dest) + ".altwf-push-lock").exists())
        self.assertFalse((self.physical(plan) / "applying").exists())
        self.assertEqual(self.execute(server.build_push_cleanup(plan)).returncode, 0)
        self.assertTrue((self.physical(plan) / "snapshot.ready").exists())

    def test_failed_snapshot_is_not_kept_as_usable_backup(self):
        plan = self.prepare()
        result = self.execute(self.apply(plan), self.copy + 'tar() { return 8; }\n')
        self.assertEqual(result.returncode, 8, result.stderr)
        self.assertFalse(Path(str(self.dest) + ".altwf-push-lock").exists())
        self.assertEqual(self.execute(server.build_push_cleanup(plan)).returncode, 0)
        self.assertFalse(self.physical(plan).exists())

    def test_cleanup_never_adopts_preexisting_stage_or_snapshot(self):
        for field in ("staging", "snapshot"):
            with self.subTest(field=field):
                plan = self.prepare()
                root = self.physical(plan)
                sentinel = root / Path(plan[field]).name
                if field == "staging":
                    sentinel.mkdir()
                    sentinel = sentinel / "keep"
                sentinel.write_bytes(b"foreign data")
                self.assertNotEqual(self.execute(self.apply(plan), self.copy).returncode, 0)
                result = self.execute(server.build_push_cleanup(plan))
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("ERROR", result.stderr)
                self.assertEqual(sentinel.read_bytes(), b"foreign data")
                self.assertFalse((root / "applying").exists())
                self.assertEqual((self.dest / "version.txt").read_text(), "before")

    def test_stage_replaced_during_sync_is_preserved(self):
        plan = self.prepare()
        replace = 'rsync() { mv -- "$S" "$R/original"; mkdir -- "$S"; echo keep > "$S/other"; }\n'
        result = self.execute(self.apply(plan), replace)
        self.assertNotEqual(result.returncode, 0, result.stderr)
        self.assertFalse(Path(str(self.dest) + ".altwf-push-lock").exists())
        self.assertNotEqual(self.execute(server.build_push_cleanup(plan)).returncode, 0)
        stage = self.physical(plan) / Path(plan["staging"]).name
        self.assertEqual((stage / "other").read_text().strip(), "keep")

    def test_stage_cleanup_unlinks_nested_symlink_without_following_it(self):
        plan = self.prepare()
        if os.name == "nt":
            self.env["MSYS"] = "winsymlinks:sys"
        prelude = '''rsync() {
  mkdir -- "$S/sub"
  ln -s -- "$D" "$S/sub/link" || return 77
  [ -L "$S/sub/link" ] || return 77
  cp -- "$S/version.txt" "$D/version.txt"
}
'''
        result = self.execute(self.apply(plan), prelude)
        if result.returncode == 77:
            self.skipTest("本机 sh 无法建立符号链接")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("仅移除链接本身", result.stdout)
        self.assertEqual((self.dest / "version.txt").read_text(), "after")
        self.assertEqual((self.dest / ".env").read_text(), "synthetic server setting")
        self.assertFalse((self.physical(plan) / Path(plan["staging"]).name).exists())
        self.assertEqual(self.execute(server.build_push_cleanup(plan)).returncode, 0)

    def test_stage_root_replaced_with_symlink_keeps_link_and_sync_error(self):
        plan = self.prepare()
        if os.name == "nt":
            self.env["MSYS"] = "winsymlinks:sys"
        prelude = '''rsync() {
  mv -- "$S" "$R/original"
  ln -s -- "$D" "$S" || return 77
  [ -L "$S" ] || return 77
  return 17
}
'''
        result = self.execute(self.apply(plan), prelude)
        if result.returncode == 77:
            self.skipTest("本机 sh 无法建立符号链接")
        self.assertEqual(result.returncode, 17, result.stderr)
        self.assertIn("ERROR", result.stderr)
        self.assertNotEqual(self.execute(server.build_push_cleanup(plan)).returncode, 0)
        test_link = 'test -L ' + shlex.quote(plan["staging"])
        self.assertEqual(subprocess.run([self.shell, "-c", test_link], env=self.env, timeout=10).returncode, 0)
        self.assertEqual((self.dest / "version.txt").read_text(), "before")
        self.assertFalse(Path(str(self.dest) + ".altwf-push-lock").exists())

    def test_incomplete_stage_removal_is_reported_and_not_retried(self):
        plan = self.prepare()
        result = self.execute(self.apply(plan), self.copy + 'rm() { return 0; }\n')
        root = self.physical(plan)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("ERROR", result.stderr)
        self.assertFalse(Path(str(self.dest) + ".altwf-push-lock").exists())
        self.assertFalse((root / "applying").exists())
        self.assertNotEqual(self.execute(server.build_push_cleanup(plan)).returncode, 0)
        self.assertTrue((root / Path(plan["staging"]).name / "version.txt").exists())
        self.assertTrue((root / "snapshot.ready").is_file())

    def test_cleanup_detects_noop_and_accepts_missing_package(self):
        plan = self.prepare()
        root = self.physical(plan)
        cleanup = server.build_push_cleanup(plan)
        result = self.execute(cleanup, 'rm() { return 0; }\n')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("ERROR", result.stderr)
        self.assertTrue((root / "owner").exists())
        (root / Path(plan["remote_tarball"]).name).unlink()
        self.assertEqual(self.execute(cleanup).returncode, 0)
        self.assertFalse(root.exists())
        self.assertEqual(self.execute(cleanup).returncode, 0)

    def test_lock_with_changed_owner_is_not_released(self):
        plan = self.prepare()
        entered, release = self.root / "entered", self.root / "release"
        proc = self.spawn(self.apply(plan), self.blocking_copy(entered, release))
        try:
            self.wait_file(entered)
            lock = Path(str(self.dest) + ".altwf-push-lock")
            (lock / ("owner-" + plan["run_id"])).rmdir()
            foreign = lock / "owner-foreign-run"
            foreign.mkdir()
        finally:
            release.touch()
        proc.communicate(timeout=10)
        self.assertNotEqual(proc.returncode, 0)
        self.assertTrue(foreign.is_dir())

    def test_cleanup_with_changed_run_owner_refuses_all_deletion(self):
        plan = self.prepare()
        root = self.physical(plan)
        (root / "owner").write_text("another run", encoding="utf-8")
        result = self.execute(server.build_push_cleanup(plan))
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue((root / Path(plan["remote_tarball"]).name).is_file())

    def test_cleanup_wins_gate_and_prevents_late_apply(self):
        plan = self.prepare()
        entered, release = self.root / "cleanup-entered", self.root / "cleanup-release"
        # cleanup 已持有原子门时，在第一次 rm 前暂停；apply 不得进入。
        prelude = ('rm() { touch -- ' + shlex.quote(posix(entered)) + '; while [ ! -f '
                   + shlex.quote(posix(release)) + ' ]; do sleep 0.05; done; command rm "$@"; }\n')
        proc = self.spawn(server.build_push_cleanup(plan), prelude)
        try:
            self.wait_file(entered)
            result = self.execute(self.apply(plan), self.copy)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual((self.dest / "version.txt").read_text(), "before")
        finally:
            release.touch()
        proc.communicate(timeout=10)
        self.assertEqual(proc.returncode, 0)
        self.assertFalse(self.physical(plan).exists())
        self.assertFalse(Path(str(self.dest) + ".altwf-push-lock").exists())


if __name__ == "__main__":
    unittest.main()
