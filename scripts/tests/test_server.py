"""服务器选择、连接参数与离线配置检查；所有凭据均为临时假数据。"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock


SPEC = importlib.util.spec_from_file_location("server", Path(__file__).resolve().parents[1] / "server.py")
server = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(server)


class ServerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.config = Path(self.temp.name) / "secrets.json"
        self.key = Path(self.temp.name) / "fake-private-key"
        self.key.write_text("fake test key", encoding="utf-8")
        self.config_patch = mock.patch.object(server, "SECRETS", self.config)
        self.config_patch.start()
        self.addCleanup(self.config_patch.stop)
        server._SENSITIVE.clear()
        server._USERS.clear()
        self.first = {
            "host": "alpha.example.invalid", "user": "sample_admin",
            "port": 2222, "key_path": str(self.key), "password": "fake-test-password",
        }
        self.second = {"ssh_alias": "test-bravo"}
        self.write_config({"alpha": self.first, "bravo": self.second, "api": {"api_key": "fake-api-token"}})

    def write_config(self, value):
        self.config.write_text(json.dumps(value), encoding="utf-8")

    def invoke(self, *args):
        output, errors = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            try:
                code = server.main(list(args))
            except SystemExit as exc:
                code = exc.code
        return code, output.getvalue() + errors.getvalue()

    def test_offline_commands_never_launch_process_or_reveal_credentials(self):
        with mock.patch.object(server.subprocess, "run", side_effect=AssertionError("不得联网")):
            for args in (("list",), ("check",), ("check", "--server", "alpha")):
                code, output = self.invoke(*args)
                self.assertEqual(code, 0, output)
                self.assertIn("alpha", output)
                for value in (*self.first.values(), "test-bravo", "fake-api-token"):
                    self.assertNotIn(str(value), output)
                self.assertNotIn("api |", output)

    def test_multiple_servers_require_selection_even_if_one_is_unconfigured(self):
        self.write_config({"alpha": self.first, "pending": {"host": "<待填>"}})
        with mock.patch.object(server.subprocess, "run") as run:
            code, output = self.invoke("ps")
            self.assertNotEqual(code, 0)
            self.assertIn("--server", output)
            run.assert_not_called()

    def test_single_server_remains_compatible(self):
        self.write_config({"alpha": self.first, "api": {"api_key": "fake"}})
        with mock.patch.object(server.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "", "")) as run:
            code, output = self.invoke("ps")
            self.assertEqual(code, 0, output)
            self.assertEqual(run.call_args.args[0][-2], "sample_admin@alpha.example.invalid")

    def test_selection_before_or_after_subcommand_reaches_only_that_target(self):
        for args in (("--server", "bravo", "ps"), ("ps", "--server", "bravo")):
            with self.subTest(args=args), mock.patch.object(server.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "", "")) as run:
                code, output = self.invoke(*args)
                self.assertEqual(code, 0, output)
                self.assertEqual(run.call_args.args[0][-2], "test-bravo")
                self.assertNotIn("alpha.example.invalid", str(run.call_args))

    def test_conflicting_targets_fail_before_any_connection(self):
        with mock.patch.object(server.subprocess, "run") as run:
            for args in (
                ("--server", "alpha", "ps", "--server", "bravo"),
                ("--server", "alpha", "--server", "bravo", "ps"),
                ("ps", "--server", "alpha", "--server", "bravo"),
            ):
                with self.subTest(args=args):
                    code, output = self.invoke(*args)
                    self.assertEqual(code, 2, output)
            run.assert_not_called()

    def test_unknown_target_and_nonserver_entry_are_rejected(self):
        with mock.patch.object(server.subprocess, "run") as run:
            for target in ("missing", "api"):
                for command in ("check", "ps"):
                    self.assertNotEqual(self.invoke(command, "--server", target)[0], 0)
            run.assert_not_called()

    def test_placeholder_alias_and_fields_fall_back_to_direct_defaults(self):
        entry = {"host": "  alpha.example.invalid  ", "ssh_alias": " <别名> ",
                 "port": "<端口>", "user": " <用户> ", "key_path": " <私钥> "}
        normalized = server.normalize_server(entry)
        self.assertEqual(normalized, {"host": "alpha.example.invalid", "port": 22, "user": "root", "key_path": ""})
        self.assertEqual(server.ssh_cmd(entry)[-1], "root@alpha.example.invalid")
        self.assertNotIn("-i", server.scp_cmd(entry))

    def test_alias_identity_is_consistent_for_ssh_and_scp(self):
        entry = {"ssh_alias": "test-bravo", "host": "ignored.invalid", "port": 2222,
                 "user": "ignored_user", "key_path": "<ignored-key>"}
        ssh, scp = server.ssh_cmd(entry), server.scp_cmd(entry)
        self.assertEqual(ssh[-1], "test-bravo")
        self.assertEqual(server.scp_target(entry, "/tmp/file"), "test-bravo:/tmp/file")
        self.assertNotIn("-p", ssh)
        self.assertNotIn("-P", scp)
        self.assertNotIn("-i", ssh)
        self.assertNotIn("-i", scp)

    def test_direct_identity_is_consistent_for_ssh_and_scp(self):
        ssh, scp = server.ssh_cmd(self.first), server.scp_cmd(self.first)
        self.assertEqual(ssh[ssh.index("-p") + 1], "2222")
        self.assertEqual(scp[scp.index("-P") + 1], "2222")
        self.assertEqual(ssh[ssh.index("-i") + 1], str(self.key))
        self.assertEqual(scp[scp.index("-i") + 1], str(self.key))
        self.assertEqual(server.scp_target(self.first, "/tmp/file"), "sample_admin@alpha.example.invalid:/tmp/file")

    def test_ipv6_scp_target_uses_brackets(self):
        for host in ("2001:db8::7", "[2001:db8::7]"):
            entry = {"host": host, "user": "tester"}
            self.assertEqual(server.scp_target(entry, "/tmp/file"), "tester@[2001:db8::7]:/tmp/file")
            self.assertEqual(server.ssh_cmd(entry)[-1], "tester@2001:db8::7")

    def test_explicit_known_hosts_applies_to_both_modes_and_is_masked(self):
        known_hosts = Path(self.temp.name) / "known hosts"
        known_hosts.write_text("fake known host", encoding="utf-8")
        for mode in (self.first, self.second):
            entry = {**mode, "known_hosts_path": str(known_hosts), "bootstrap_password": "fake-bootstrap-password"}
            self.write_config({"target": entry})
            for builder in (server.ssh_cmd, server.scp_cmd):
                command = builder(entry)
                self.assertIn("StrictHostKeyChecking=yes", command)
                self.assertIn(f'UserKnownHostsFile="{known_hosts.as_posix()}"', command)
            self.assertEqual(self.invoke("check")[0], 0)
            response = subprocess.CompletedProcess([], 1, str(known_hosts),
                                                   json.dumps(str(known_hosts)) + " fake-bootstrap-password")
            with mock.patch.object(server.subprocess, "run", return_value=response):
                code, output = self.invoke("ps", "--server", "target")
                self.assertEqual(code, 1)
                self.assertNotIn(str(known_hosts), output)
                self.assertNotIn(known_hosts.as_posix(), output)
                self.assertNotIn(str(known_hosts).replace("\\", "\\\\"), output)
                self.assertNotIn("fake-bootstrap-password", output)

    def test_missing_or_placeholder_known_hosts(self):
        entry = {**self.first, "known_hosts_path": "<待填>"}
        self.assertNotIn("StrictHostKeyChecking=yes", server.ssh_cmd(entry))
        self.write_config({"target": {**self.second, "known_hosts_path": str(self.key.parent / "missing-hosts")}})
        self.assertNotEqual(self.invoke("check")[0], 0)

    def test_invalid_fields_fail_without_echoing_the_values(self):
        invalid = [
            {"host": "-oProxyCommand=bad"}, {"ssh_alias": "-Fbad"},
            {"host": "host;bad"}, {"host": "user@host"},
            {"host": "bad\nhost"}, {"host": ["bad"]},
            {"host": "alpha.example.invalid", "user": "bad user"},
            {"host": "alpha.example.invalid", "port": True},
            {"host": "alpha.example.invalid", "port": 0},
            {"host": "alpha.example.invalid", "port": 65536},
            {"host": "alpha.example.invalid", "port": "badport"},
            {"host": "alpha.example.invalid", "key_path": str(self.key.parent / "not-here")},
        ]
        with mock.patch.object(server.subprocess, "run") as run:
            for entry in invalid:
                with self.subTest(entry=entry):
                    self.write_config({"broken": entry})
                    code, output = self.invoke("check")
                    self.assertNotEqual(code, 0)
                    self.assertIn("无效", output)
                    self.assertNotIn("alpha.example.invalid", output)
                    self.assertNotIn("badport", output)
                    self.assertNotIn(str(self.key.parent), output)
            run.assert_not_called()

    def test_invalid_root_duplicate_fields_and_bom(self):
        for text in ('[]', '{"alpha":{"host":"fake-one","host":"fake-two"}}', '{"alpha":'):
            self.config.write_text(text, encoding="utf-8")
            code, output = self.invoke("check")
            self.assertNotEqual(code, 0)
            self.assertNotIn("fake-one", output)
            self.assertNotIn("fake-two", output)
        self.config.write_text(json.dumps({"bravo": self.second}), encoding="utf-8-sig")
        self.assertEqual(self.invoke("check")[0], 0)

    def test_output_is_masked_but_executed_arguments_are_preserved(self):
        message = f"sample_admin@alpha.example.invalid key={self.key} escaped={json.dumps(str(self.key))} fake-test-password /root/data"
        response = subprocess.CompletedProcess([], 1, message, message)
        with mock.patch.object(server.subprocess, "run", return_value=response) as run:
            code, output = self.invoke("ps", "--server", "alpha")
            self.assertEqual(code, 1)
            self.assertIn("sample_admin@alpha.example.invalid", run.call_args.args[0])
            for value in ("sample_admin", "alpha.example.invalid", "fake-test-password", str(self.key)):
                self.assertNotIn(value, output)
            self.assertNotIn(str(self.key).replace("\\", "\\\\"), output)
            self.assertIn("/root/data", output)
        server._USERS[:] = ["root"]
        self.assertEqual(server._mask_text("root@<hidden> /root/data"), "<user>@<hidden> /root/data")

    def test_write_command_stays_dry_run_without_yes(self):
        with mock.patch.object(server.subprocess, "run") as run:
            code, output = self.invoke("exec", "--server", "alpha", "--", "echo safe")
            self.assertEqual(code, 0, output)
            self.assertIn("--yes", output)
            run.assert_not_called()

    def doctor_response(self, command, **kwargs):
        remote = command[-1]
        output = "DOCKER_MISSING\n" if "echo DOCKER_PRESENT" in remote else "ok\n"
        return subprocess.CompletedProcess(command, 0, output, "")

    def test_doctor_accepts_new_host_without_docker_and_skips_container_commands(self):
        with mock.patch.object(server.shutil, "which", return_value="fake-tool"), \
                mock.patch.object(server.subprocess, "run", side_effect=self.doctor_response) as run:
            code, output = self.invoke("doctor", "--server", "alpha")
            self.assertEqual(code, 0, output)
            self.assertIn("Docker 未安装", output)
            commands = [call.args[0][-1] for call in run.call_args_list]
            self.assertFalse(any(command.startswith(("docker ps", "docker network", "docker --version")) for command in commands))
            self.assertFalse(any("install" in command for command in commands))

    def test_doctor_reports_installed_docker_command_failures(self):
        for failed in ("docker --version", "docker ps", "docker network ls"):
            def response(command, **kwargs):
                remote = command[-1]
                if "echo DOCKER_PRESENT" in remote:
                    return subprocess.CompletedProcess(command, 0, "DOCKER_PRESENT\n", "")
                if remote.startswith(failed):
                    return subprocess.CompletedProcess(command, 1, "", "simulated docker failure")
                return subprocess.CompletedProcess(command, 0, "ok\n", "")

            with self.subTest(failed=failed), \
                    mock.patch.object(server.shutil, "which", return_value="fake-tool"), \
                    mock.patch.object(server.subprocess, "run", side_effect=response):
                code, output = self.invoke("doctor", "--server", "alpha")
                self.assertEqual(code, 1, output)
                self.assertIn("simulated docker failure", output)
                self.assertNotIn("Docker 未安装", output)

    def test_doctor_probe_failure_is_not_reported_as_docker_missing(self):
        def response(command, **kwargs):
            if "echo DOCKER_PRESENT" in command[-1]:
                return subprocess.CompletedProcess(command, 255, "", "simulated connection failure")
            return subprocess.CompletedProcess(command, 0, "ok\n", "")

        with mock.patch.object(server.shutil, "which", return_value="fake-tool"), \
                mock.patch.object(server.subprocess, "run", side_effect=response) as run:
            code, output = self.invoke("doctor", "--server", "alpha")
            self.assertEqual(code, 1, output)
            self.assertIn("无法确认 Docker 安装状态", output)
            self.assertNotIn("Docker 未安装", output)
            self.assertFalse(any(call.args[0][-1].startswith("docker ps") for call in run.call_args_list))


if __name__ == "__main__":
    unittest.main()
