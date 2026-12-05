"""备份回归：只操作临时合成文件，不读私有配置、不连接 SSH。"""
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
import unittest
from types import SimpleNamespace
from unittest import mock


SPEC = importlib.util.spec_from_file_location("server_backup", Path(__file__).resolve().parents[1] / "server.py")
server = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(server)


def find_shell() -> str | None:
    shell = shutil.which("sh")
    if shell:
        return shell
    # Windows 上使用已安装 Git 同目录的 POSIX 工具，不下载或改全局 PATH。
    git = shutil.which("git")
    if git and os.name == "nt":
        candidate = Path(git).resolve().parents[1] / "usr/bin/sh.exe"
        if candidate.is_file():
            return str(candidate)
    return None


def shell_path(path: Path) -> str:
    value = path.resolve().as_posix()
    if os.name == "nt" and len(value) > 2 and value[1] == ":":
        return "/" + value[0].lower() + value[2:]
    return value


class BackupValidationTests(unittest.TestCase):
    def test_unsafe_or_duplicate_file_names_fail_before_config_or_connection(self):
        cases = [[], ["a", "a"], ["/etc/passwd"], ["../file"], ["a/../file"],
                 ["a//file"], ["./file"], ["a/"], ["a\\file"], ["C:relative"],
                 ["backups/old/file"], ["a\nfile"], ["a\x00file"]]
        with mock.patch.object(server, "load_server") as load, mock.patch.object(server, "remote") as remote, \
                contextlib.redirect_stdout(io.StringIO()):
            for files in cases:
                with self.subTest(files=files):
                    self.assertEqual(server.cmd_backup(
                        SimpleNamespace(server="synthetic", dir="/srv/test/app", files=files, yes=True)), 1)
            load.assert_not_called()
            remote.assert_not_called()

    def test_invalid_backup_root_is_rejected(self):
        for directory in (".", "relative", "/", "///", "/srv/../etc", "/srv/./app", "/srv/app\n"):
            with self.subTest(directory=directory), self.assertRaises(ValueError):
                server.build_backup_script(directory, ["config.json"])

    def test_dry_run_never_connects_and_failure_is_not_reported_as_success(self):
        args = SimpleNamespace(server="synthetic", dir="/srv/test/app", files=["config.json"], yes=False)
        with mock.patch.object(server, "load_server", return_value=("synthetic", {"ssh_alias": "test"})), \
                mock.patch.object(server, "remote") as remote, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(server.cmd_backup(args), 0)
            remote.assert_not_called()
            args.yes = True
            remote.return_value = subprocess.CompletedProcess([], 1, "", "synthetic failure")
            self.assertEqual(server.cmd_backup(args), 1)


@unittest.skipUnless(find_shell(), "需要本机已安装的 POSIX sh 与 coreutils；不自动安装")
class BackupFilesystemTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="server-backup-test-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "deployment with spaces"
        self.root.mkdir()
        self.shell = find_shell()
        self.env = os.environ.copy()
        self.env["PATH"] = str(Path(self.shell).parent) + os.pathsep + self.env.get("PATH", "")
        self.env["MSYS2_ARG_CONV_EXCL"] = "*"
        self.env["MSYS"] = "winsymlinks:nativestrict"

    def write(self, name: str, data: bytes = b"synthetic configuration") -> Path:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def run_shell(self, body: str) -> subprocess.CompletedProcess:
        return subprocess.run([self.shell, "-c", body], cwd=self.root, env=self.env,
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20)

    def backup(self, files: list[str], prelude: str = "") -> subprocess.CompletedProcess:
        command = server.build_backup_script(shell_path(self.root), files)
        # 与 SSH 端运行相同的 sh 脚本；prelude 只为离线注入磁盘故障。
        body = shlex.split(command)[2]
        return self.run_shell(prelude + "\n" + body)

    def runs(self) -> list[Path]:
        return sorted((self.root / "backups").glob("backup-*"))

    def test_same_basename_preserves_each_relative_path_and_verified_manifest(self):
        self.write("data/config.json", b"data-value")
        self.write("config/config.json", b"config-value")
        result = self.backup(["data/config.json", "config/config.json"])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        backup, = self.runs()
        self.assertEqual((backup / "files/data/config.json").read_bytes(), b"data-value")
        self.assertEqual((backup / "files/config/config.json").read_bytes(), b"config-value")
        self.assertEqual((backup / "COMPLETE").read_text().strip(), "files=2")
        self.assertEqual(len((backup / "manifest.md5").read_text().splitlines()), 2)
        self.assertIn("BACKUP_DIR:", result.stdout)
        check = "cd " + shlex.quote(shell_path(backup / "files")) + "; md5sum -c ../manifest.md5"
        self.assertEqual(self.run_shell(check).returncode, 0)
        (backup / "files/config/config.json").write_bytes(b"tampered")
        self.assertNotEqual(self.run_shell(check).returncode, 0)

    def test_same_timestamp_runs_do_not_replace_previous_backup(self):
        self.write(".env", b"synthetic-first")
        fixed_clock = "date() { printf '20000101-000000\\n'; }"
        self.assertEqual(self.backup([".env"], fixed_clock).returncode, 0)
        self.write(".env", b"synthetic-second")
        self.assertEqual(self.backup([".env"], fixed_clock).returncode, 0)
        backups = self.runs()
        self.assertEqual(len(backups), 2)
        self.assertEqual({(b / "files/.env").read_bytes() for b in backups},
                         {b"synthetic-first", b"synthetic-second"})
        self.assertTrue(all(b.name.startswith("backup-20000101-000000-") for b in backups))

    def test_missing_file_preflight_creates_no_backup(self):
        self.write("existing.json")
        result = self.backup(["existing.json", "missing.json"])
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.root / "backups").exists())
        self.assertNotIn("BACKUP_DIR:", result.stdout)

    def test_directory_input_is_rejected_before_writes(self):
        (self.root / "data").mkdir()
        self.assertNotEqual(self.backup(["data"]).returncode, 0)
        self.assertFalse((self.root / "backups").exists())

    def test_shell_metacharacters_remain_literal_file_names(self):
        # Windows 文件名允许这些字符；单引号、美元符号不得进入 shell 语法。
        name = "quoted dir/a'$(echo injected).json"
        self.write(name, b"literal-name")
        result = self.backup([name])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        backup, = self.runs()
        self.assertEqual((backup / "files" / name).read_bytes(), b"literal-name")
        self.assertFalse((backup / "files/quoted dir/ainjected.json").exists())

    def test_copy_failure_leaves_incomplete_backup_and_nonzero_status(self):
        self.write("config.json")
        result = self.backup(["config.json"], "cat() { return 9; }")
        self.assertNotEqual(result.returncode, 0)
        backup, = self.runs()
        self.assertFalse((backup / "COMPLETE").exists())
        self.assertIn("INCOMPLETE:", result.stderr)
        self.assertNotIn("BACKUP_DIR:", result.stdout)

    def test_bad_copy_or_checksum_failure_never_gets_complete_marker(self):
        self.write("config.json")
        for prelude in ("cat() { command cat \"$@\"; printf 'corruption'; }",
                        "md5sum() { return 11; }"):
            with self.subTest(prelude=prelude):
                result = self.backup(["config.json"], prelude)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("INCOMPLETE:", result.stderr)
                self.assertTrue(all(not (b / "COMPLETE").exists() for b in self.runs()))

    def test_existing_destination_is_never_overwritten(self):
        self.write("config.json", b"new-value")
        # 模拟目录创建后已有目标文件；noclobber 必须失败，而非覆盖或静默跳过。
        prelude = r'''
mkdir() {
  command mkdir "$@" || return
  case "$*" in
    *"/files") printf 'old-sentinel' > "$2/config.json" ;;
  esac
}
'''
        result = self.backup(["config.json"], prelude)
        self.assertNotEqual(result.returncode, 0)
        backup, = self.runs()
        self.assertEqual((backup / "files/config.json").read_bytes(), b"old-sentinel")
        self.assertFalse((backup / "COMPLETE").exists())

    def symlink_or_skip(self, target: Path, link: Path):
        result = self.run_shell("ln -s -- " + shlex.quote(shell_path(target)) + " " + shlex.quote(shell_path(link)))
        if result.returncode or not link.is_symlink():
            self.skipTest("本机未提供可用的原生符号链接权限")

    def test_source_symlink_cannot_read_outside_deployment(self):
        outside = Path(self.temp.name) / "outside.json"
        outside.write_bytes(b"outside-sentinel")
        self.symlink_or_skip(outside, self.root / "linked.json")
        self.assertNotEqual(self.backup(["linked.json"]).returncode, 0)
        self.assertFalse((self.root / "backups").exists())
        self.assertEqual(outside.read_bytes(), b"outside-sentinel")

    def test_parent_symlink_cannot_read_outside_deployment(self):
        outside = Path(self.temp.name) / "outside"
        outside.mkdir()
        (outside / "config.json").write_bytes(b"outside-sentinel")
        self.symlink_or_skip(outside, self.root / "linked")
        self.assertNotEqual(self.backup(["linked/config.json"]).returncode, 0)
        self.assertFalse((self.root / "backups").exists())

    def test_backup_root_symlink_cannot_redirect_writes(self):
        self.write("config.json")
        outside = Path(self.temp.name) / "outside"
        outside.mkdir()
        self.symlink_or_skip(outside, self.root / "backups")
        self.assertNotEqual(self.backup(["config.json"]).returncode, 0)
        self.assertEqual(list(outside.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
