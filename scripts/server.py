#!/usr/bin/env python3
"""服务器运维封装（alt_workflow · skills/server-ops）。

设计原则：
- **只读优先**：list / check 离线检查；doctor / ps / health / logs / pull 随时可跑；
  写操作（exec / push / backup）必须显式加 `--yes`，否则只打印将要执行的命令。
- **目标显式**：`--server <条目名>` 选择 `private/secrets.json` 里的服务器条目（带 host 或 ssh_alias 的条目）；
  只有一个服务器条目时可省略，有多个时必须指定，否则报错退出，避免把命令发到错误的服务器。
  每条命令开头打印目标条目名。
- **凭据不回显**：连接信息只从 `private/secrets.json` 读取，
  已知连接信息在打印的命令与响应中脱敏；认证走 SSH 别名或密钥（不支持密码认证）。
- **push 有护栏**：--dest 拒绝浅层/系统目录；rsync --delete 不删排除项；同步前在服务器 /tmp 打快照并给出回滚命令。
- 只用 Python 标准库 + 本机 `ssh` / `scp` / `tar`。

用法示例（有多个服务器条目时每条都要加 --server <条目名>，写在子命令前后均可）：
    python scripts/server.py list
    python scripts/server.py check
    python scripts/server.py --server vps_la doctor
    python scripts/server.py ps --server vps_la
    python scripts/server.py health --port 8787
    python scripts/server.py logs --container loomy-proxy --tail 100
    python scripts/server.py exec --yes -- 'uname -a'
    python scripts/server.py backup --yes --dir <部署目录> --files data/accounts.json data/keys.json
    python scripts/server.py push --yes --src <本地项目> --dest <服务器源码目录>
    python scripts/server.py pull --remote <服务器文件> --local <本机路径>
"""
from __future__ import annotations

import argparse
import datetime
import ipaddress
import json
import os
import posixpath
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SECRETS = ROOT / "private" / "secrets.json"

# push 时默认排除的内容（运行期数据与凭据一律不上服务器）；
# 服务器端 rsync --delete 同样排除它们，保证目标目录里的同名文件不会被删
DEFAULT_EXCLUDES = [".git", "node_modules", "data", "secrets", "config/config.json",
                    ".env", "backups", ".deploy-tmp"]

# push --dest 不允许落在这些目录本身（rsync --delete 会清空它们）
PROTECTED_DESTS = {"/", "/root", "/home", "/etc", "/var", "/usr", "/opt", "/srv", "/tmp",
                   "/www", "/www/wwwroot", "/www/server", "/boot", "/bin", "/sbin", "/lib"}

READ_ONLY_HINT = "只打印将要执行的命令；确认无误后加 --yes 真正执行"

# 仅用于输出脱敏，绝不修改传给 subprocess 的参数。
_SENSITIVE: list[str] = []
_USERS: list[str] = []


class ConfigError(ValueError):
    """可直接展示的配置错误；消息不得包含配置值。"""


class ServerSelection(argparse.Action):
    """重复指定同一目标可接受，不同目标必须报错，不能以后者覆盖。"""

    def __call__(self, parser, namespace, values, option_string=None):
        previous = getattr(namespace, self.dest, None)
        if previous is not None and previous != values:
            parser.error("重复的 --server 不一致，拒绝选择目标")
        setattr(namespace, self.dest, values)


def out(text: str = "") -> None:
    print(text)


def head(title: str) -> None:
    out()
    out(f"── {title} " + "─" * max(0, 60 - len(title)))


def die(msg: str, code: int = 1):
    out(f"ERROR: {msg}")
    sys.exit(code)


# Git Bash(MSYS) 会把形如 /www/... 的参数改写成 <Git 安装目录>/www/...，这里还原回服务器路径
MSYS_SEGMENTS = ("www", "wwwroot", "etc", "var", "opt", "root", "srv", "home", "usr", "tmp")


def fix_msys_path(value: str) -> str:
    """还原被 Git Bash 改写的 POSIX 路径（只用于远程路径参数）。

    Git Bash(MSYS) 会把 `python 脚本.py --dest /www/x` 里的 `/www/x` 当成自己的路径改写掉，
    因此远程路径参数都要过这里：能认出来的自动还原，认不出来的直接报错（避免把本地路径当远程用）。
    """
    if not re.match(r"^[A-Za-z]:[\\/]", value):
        return value
    parts = [p for p in re.split(r"[\\/]+", value) if p]
    low = [p.lower() for p in parts]
    # 1) /tmp/... 会被映射到 Windows 临时目录（C:\Users\…\AppData\Local\Temp\…）
    for i in range(1, len(low) - 2):
        if low[i:i + 3] == ["appdata", "local", "temp"]:
            rest = parts[i + 3:]
            fixed = "/tmp" + ("/" + "/".join(rest) if rest else "")
            out(f"  注意：Git Bash 改写了路径，已把 {value} 还原为 {fixed}")
            return fixed
    # 2) 常见服务器目录段（/www/... → <Git 安装目录>/www/...）
    for i, part in enumerate(parts[1:], start=1):
        if part.lower() in MSYS_SEGMENTS:
            fixed = "/" + "/".join(parts[i:])
            out(f"  注意：Git Bash 改写了路径，已把 {value} 还原为 {fixed}")
            return fixed
    die(f"远程路径参数被 Git Bash 改写成了 {value}；请改用 "
        f"`MSYS_NO_PATHCONV=1 python scripts/server.py …` 重跑")


# ---------------------------------------------------------------- 连接信息

def server_entry_names(data: dict) -> list[str]:
    """secrets.json 里的服务器条目：带 host 或 ssh_alias 字段的条目（与 call_agent.py --doctor 的判断一致）。"""
    return [k for k, v in data.items()
            if not k.startswith("_") and isinstance(v, dict) and ("host" in v or "ssh_alias" in v)]


def _unique_object(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ConfigError("private/secrets.json 含重复 JSON 字段，请在本机修正")
        result[key] = value
    return result


def read_server_data() -> dict:
    """读取配置，但错误信息不带原文、路径或字段值。"""
    try:
        data = json.loads(SECRETS.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique_object)
    except FileNotFoundError:
        raise ConfigError("缺少 private/secrets.json（从 private.example/ 复制后填写）") from None
    except json.JSONDecodeError as exc:
        raise ConfigError(f"private/secrets.json 不是合法 JSON（第 {exc.lineno} 行，第 {exc.colno} 列）") from None
    except (OSError, UnicodeError):
        raise ConfigError("无法读取 private/secrets.json，请检查权限与 UTF-8 编码") from None
    if not isinstance(data, dict):
        raise ConfigError("private/secrets.json 顶层必须是 JSON 对象")
    if any(not key or any(ord(c) < 32 or ord(c) == 127 for c in key) for key in data):
        raise ConfigError("private/secrets.json 条目名不能为空或含控制字符")
    return data


def _text_field(entry: dict, field: str) -> str:
    value = entry.get(field)
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ConfigError(f"{field} 必须是字符串")
    if any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ConfigError(f"{field} 不能含控制字符")
    value = value.strip()
    return "" if value.startswith("<") else value


def normalize_server(entry: dict, *, check_key: bool = False) -> dict:
    """别名模式完全沿用 ssh_config；直接连接模式才使用其他字段。"""
    known_hosts = _text_field(entry, "known_hosts_path")
    if known_hosts and check_key:
        _check_file(known_hosts, "known_hosts_path")
    extra = {"known_hosts_path": known_hosts} if known_hosts else {}
    alias = _text_field(entry, "ssh_alias")
    if alias:
        if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", alias):
            raise ConfigError("ssh_alias 必须是单个 SSH 别名，不能含选项、空白或路径")
        return {"ssh_alias": alias, **extra}

    host = _text_field(entry, "host")
    if not host:
        raise ConfigError("host 与 ssh_alias 均未填写（占位值视为未填写）")
    if host.startswith("[") and host.endswith("]"):
        host = host[1:-1]
    if ":" in host:
        try:
            ipaddress.IPv6Address(host)
        except ValueError:
            raise ConfigError("host 不是有效的 IPv6 地址") from None
        if not re.fullmatch(r"[A-Za-z0-9_.:%-]+", host):
            raise ConfigError("host 含不支持的字符")
    elif not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", host):
        raise ConfigError("host 必须是主机名或 IP，不能含选项、用户、空白或路径")

    user = _text_field(entry, "user") or "root"
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]*\$?", user):
        raise ConfigError("user 不是支持的 SSH 用户名格式")
    port = entry.get("port")
    if isinstance(port, str):
        port = port.strip()
        if not port or port.startswith("<"):
            port = None
        elif not re.fullmatch(r"[0-9]+", port):
            raise ConfigError("port 必须是 1 到 65535 的整数")
        else:
            port = int(port)
    if port is None:
        port = 22
    if type(port) is not int or not 1 <= port <= 65535:
        raise ConfigError("port 必须是 1 到 65535 的整数")
    key = _text_field(entry, "key_path")
    if key and check_key:
        _check_file(key, "key_path")
    return {"host": host, "user": user, "port": port, "key_path": key, **extra}


def _check_file(value: str, field: str) -> None:
    try:
        exists = Path(value).expanduser().is_file()
    except (OSError, RuntimeError, ValueError):
        exists = False
    if not exists:
        raise ConfigError(f"{field} 指向的文件不存在或不可访问")


def _remember_sensitive(entry: dict) -> None:
    for field in ("host", "ssh_alias", "key_path", "known_hosts_path", "password", "bootstrap_password"):
        value = entry.get(field)
        if isinstance(value, str) and value.strip() and not value.strip().startswith("<"):
            _SENSITIVE.append(value.strip())
            if field in ("key_path", "known_hosts_path"):
                _SENSITIVE.append(value.strip().replace("\\", "\\\\"))
                try:
                    path = Path(value.strip()).expanduser()
                    _SENSITIVE.extend((str(path), path.as_posix(), str(path).replace("\\", "\\\\")))
                except (OSError, RuntimeError, ValueError):
                    pass  # 未参与连接的旧字段不应阻断别名模式。
    user = entry.get("user")
    if isinstance(user, str) and user.strip() and not user.strip().startswith("<"):
        _USERS.append(user.strip())


def load_server(name: str | None) -> tuple[str, dict]:
    data = read_server_data()
    names = server_entry_names(data)
    if not name:
        if not names:
            die("private/secrets.json 里没有服务器条目（带 host 或 ssh_alias 的条目）")
        if len(names) > 1:
            die(f"private/secrets.json 里有多个服务器条目（{'、'.join(names)}），"
                "请用 --server <条目名> 指定目标服务器")
        name = names[0]
    if name not in names:
        die(f"private/secrets.json 里没有服务器条目 `{name}`（现有服务器条目：{'、'.join(names) or '无'}）")
    raw = data[name]
    try:
        entry = normalize_server(raw, check_key=True)
    except ConfigError as exc:
        raise ConfigError(f"条目 `{name}`：{exc}") from None
    _remember_sensitive(raw)
    _remember_sensitive(entry)
    out(f"目标服务器：{name}（ssh {target_label(entry)}）")
    return name, entry


def target_label(entry: dict) -> str:
    """只显示连接模式，具体目标由上一行的服务器条目名辨认。"""
    return "<ssh-alias>" if entry.get("ssh_alias") else "<user>@<host>"


def known_hosts_options(entry: dict) -> list[str]:
    path = entry.get("known_hosts_path")
    if not path:
        return []
    path = Path(path).expanduser().as_posix().replace('"', '\\"')
    return ["-o", f'UserKnownHostsFile="{path}"', "-o", "StrictHostKeyChecking=yes"]


def ssh_cmd(entry: dict) -> list[str]:
    """构造 ssh 基础命令（不包含远程命令本身）。"""
    entry = normalize_server(entry)
    base = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "-o", "ServerAliveInterval=30"]
    base += known_hosts_options(entry)
    alias = str(entry.get("ssh_alias") or "").strip()
    if alias:
        return base + [alias]
    host = str(entry.get("host") or "").strip()
    user = str(entry.get("user") or "root").strip()
    port = str(entry.get("port") or 22)
    key = str(entry.get("key_path") or "").strip()
    cmd = base + ["-p", port]
    if key:
        cmd += ["-i", str(Path(key).expanduser())]
    return cmd + [f"{user}@{host}"]


def scp_cmd(entry: dict) -> list[str]:
    """scp 的选项部分（主机/别名由 scp_target 用 `目标:路径` 形式给出）。"""
    entry = normalize_server(entry)
    base = ["scp", "-q", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10"]
    base += known_hosts_options(entry)
    alias = str(entry.get("ssh_alias") or "").strip()
    key = str(entry.get("key_path") or "").strip()
    if alias:
        # 与 ssh 一致：别名模式的用户、端口和私钥全部由 ssh_config 提供。
        return base
    port = str(entry.get("port") or 22)
    cmd = base + ["-P", port]
    if key:
        cmd += ["-i", str(Path(key).expanduser())]
    return cmd


def scp_target(entry: dict, remote_path: str) -> str:
    """给 scp 用的 `[user@]host:path` 目标（别名优先，scp 同样认 ~/.ssh/config 别名）。"""
    entry = normalize_server(entry)
    alias = str(entry.get("ssh_alias") or "").strip()
    if alias:
        return f"{alias}:{remote_path}"
    host = str(entry.get("host") or "").strip()
    if not host:
        die("条目里既没有 ssh_alias 也没有 host，scp 无法构造目标")
    user = str(entry.get("user") or "root").strip()
    if ":" in host:
        host = f"[{host}]"
    return f"{user}@{host}:{remote_path}"


def run(cmd: list[str], quiet: bool = False) -> subprocess.CompletedProcess:
    if not quiet:
        out("$ " + " ".join(_mask(cmd)))
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")


def _mask_text(text: str) -> str:
    for value in sorted(set(_SENSITIVE), key=len, reverse=True):
        text = text.replace(value, "<hidden>")
    for user in set(_USERS):
        # 不把 /root 等路径中的同名片段替换掉。
        text = re.sub(r"(?<![\w/\\.-])" + re.escape(user) + r"(?![\w/\\.-])", "<user>", text)
    return text


def _mask(cmd: list[str]) -> list[str]:
    """打印前隐藏已知连接信息及 -i 后的私钥路径。"""
    masked, skip = [], False
    for part in cmd:
        if skip:
            masked.append("<hidden>")
            skip = False
            continue
        masked.append(_mask_text(part))
        if part in ("-i", "--password-stdin"):
            skip = True
    return masked


def check_remote_dest(dest: str, allow_shallow: bool = False) -> str:
    """push --dest 的安全检查：rsync --delete 会让目标目录与包内容完全一致。"""
    if not dest.startswith("/"):
        die(f"--dest 必须是服务器上的绝对路径：{dest}")
    if not re.fullmatch(r"[A-Za-z0-9._/@+-]+", dest):
        die(f"--dest 只允许字母、数字和 ._/@+-：{dest}")
    parts = [p for p in dest.split("/") if p]
    if any(p in (".", "..") for p in parts):
        die(f"--dest 不能包含 . 或 ..：{dest}")
    normalized = "/" + "/".join(parts)
    if normalized in PROTECTED_DESTS:
        die(f"--dest 是受保护目录 {normalized}，拒绝 --delete 同步")
    if len(parts) < 3 and not allow_shallow:
        die(f"--dest 层级太浅（{normalized}）；确认无误时加 --allow-shallow-dest")
    return normalized


def remote(entry: dict, command: str, quiet: bool = False) -> subprocess.CompletedProcess:
    return run(ssh_cmd(entry) + [command], quiet=quiet)


def show(res: subprocess.CompletedProcess, what: str = "") -> bool:
    ok = res.returncode == 0
    body = (res.stdout or "").rstrip()
    err = (res.stderr or "").rstrip()
    if body:
        out(_mask_text(body))
    if err:
        out(("[stderr] " if ok else "ERROR: ") + _mask_text(err))
    if not ok and not err:
        out(f"ERROR: {what or '命令'} 退出码 {res.returncode}")
    return ok


# ---------------------------------------------------------------- 子命令

def cmd_config(args) -> int:
    """list/check 只读本地配置，绝不启动 SSH 或其他子进程。"""
    data = read_server_data()
    names = server_entry_names(data)
    if args.server:
        if args.server not in names:
            raise ConfigError("指定的服务器条目不存在；用 list 查看条目名")
        names = [args.server]
    if not names:
        out("尚未登记服务器（需要带 host 或 ssh_alias 的条目）")
        return 1 if args.subcommand == "check" else 0
    failed = False
    out("服务器条目 | 连接模式 | 本地配置")
    for name in names:
        entry = data[name]
        alias = entry.get("ssh_alias")
        mode = "SSH 别名" if isinstance(alias, str) and alias.strip() and not alias.strip().startswith("<") else "主机直连"
        try:
            normalize_server(entry, check_key=True)
            status = "有效"
        except ConfigError as exc:
            failed = True
            status = f"无效：{exc}"
        out(f"{name} | {mode} | {status}")
    out("仅检查本地配置；未验证网络、SSH 别名解析、密钥认证或服务状态。")
    return 1 if failed else 0


def cmd_doctor(args) -> int:
    _, entry = load_server(args.server)
    problems = []

    head("本机依赖")
    for tool in ("ssh", "scp", "tar"):
        path = shutil.which(tool)
        out(f"  {tool:<5} {path or 'MISSING'}")
        if not path:
            problems.append(f"本机缺少 {tool}")
    out(f"  私钥   {'<已配置>' if entry.get('key_path') else '(用 ssh 别名/默认密钥)'}")
    out(f"  入口   ssh {target_label(entry)}")
    if not entry.get("ssh_alias") and not entry.get("key_path"):
        out("  提示   server.py 仅支持密钥登录；只有密码时按 00-服务器登记与多机管理.md 的首次接入流程处理")

    head("连通性")
    res = remote(entry, "hostname; uptime | tr -s ' '; cat /etc/os-release | sed -n 2p; uname -r")
    if not show(res, "ssh 连接"):
        problems.append("ssh 连不上（检查别名/密钥/网络）")
        out()
        out("结论：连接失败，后续检查跳过")
        return 1

    head("运行时")
    probe = remote(entry, "if command -v docker >/dev/null 2>&1; then echo DOCKER_PRESENT; "
                          "else echo DOCKER_MISSING; fi", quiet=True)
    docker_present = probe.returncode == 0 and probe.stdout.strip() == "DOCKER_PRESENT"
    if probe.returncode != 0 or probe.stdout.strip() not in ("DOCKER_PRESENT", "DOCKER_MISSING"):
        show(probe, "Docker 安装状态探测")
        problems.append("无法确认 Docker 安装状态；容器和网络检查已跳过")
    elif not docker_present:
        out("  Docker 未安装：跳过容器和 Docker 网络检查（新机可正常登记）")
    else:
        if not show(remote(entry, "docker --version"), "Docker 版本"):
            problems.append("Docker 已安装，但版本检查失败")
        compose = ("if docker compose version >/dev/null 2>&1; then docker compose version; "
                   "elif command -v docker-compose >/dev/null 2>&1; then docker-compose version; "
                   "else echo 'Compose 未安装（可选）'; fi")
        if not show(remote(entry, compose), "Compose 版本"):
            problems.append("Compose 版本检查失败")
    if not show(remote(entry, "if command -v node >/dev/null 2>&1; then node -v; "
                              "else echo 'node 未安装（宿主机可选）'; fi"), "Node 版本"):
        problems.append("Node 版本检查失败")

    head("资源")
    if not show(remote(entry, "free -m && df -h /"), "资源检查"):
        problems.append("服务器资源检查失败")

    if docker_present:
        head("容器")
        if not show(remote(entry, 'docker ps --format "{{.Names}}|{{.Image}}|{{.Status}}|{{.Ports}}"'), "容器检查"):
            problems.append("Docker 容器检查失败（检查服务状态和权限）")

        head("网络")
        if not show(remote(entry, 'docker network ls --format "{{.Name}}"'), "Docker 网络检查"):
            problems.append("Docker 网络检查失败")

    if problems:
        head("结论")
        for p in problems:
            out(f"  ✗ {p}")
        return 1
    head("结论")
    out("  ✓ 本机依赖与服务器连通性正常")
    return 0


def cmd_ps(args) -> int:
    _, entry = load_server(args.server)
    return 0 if show(remote(entry, 'docker ps --format "{{.Names}}|{{.Image}}|{{.Status}}|{{.Ports}}"')) else 1


def cmd_health(args) -> int:
    _, entry = load_server(args.server)
    url = shlex.quote(f"http://127.0.0.1:{args.port}{args.path}")
    # -w 在正文之后另起一行输出状态码；不依赖较新版本的 --fail-with-body。
    res = remote(entry, f"curl -sS -m {args.timeout} -w '\\n%{{http_code}}' -- {url}")
    if res.returncode == 0:
        body, separator, status = (res.stdout or "").rpartition("\n")
        if not separator or not re.fullmatch(r"[0-9]{3}", status):
            res = subprocess.CompletedProcess(res.args, 1, res.stdout, "健康检查缺少可验证的 HTTP 状态码")
        else:
            ok = 200 <= int(status) < 300
            error = res.stderr or ""
            if not ok:
                error += f"\n健康检查返回 HTTP {status}（要求 2xx）"
            res = subprocess.CompletedProcess(res.args, 0 if ok else 1, body, error)
    return 0 if show(res, "健康检查") else 1


def cmd_logs(args) -> int:
    _, entry = load_server(args.server)
    cmd = f"docker logs --tail {args.tail}"
    if args.since:
        cmd += f" --since {shlex.quote(args.since)}"
    # Docker 自己限制行数；不接 tail 管道，以保留日志查询的失败退出码。
    cmd += f" -- {shlex.quote(args.container)}"
    return 0 if show(remote(entry, cmd)) else 1


def cmd_exec(args) -> int:
    _, entry = load_server(args.server)
    parts = list(args.remote_command)
    if parts and parts[0] == "--":  # 只去掉分隔用的第一个 --，命令里的 -- 原样保留
        parts = parts[1:]
    command = " ".join(parts)
    if not command.strip():
        die("没给要执行的命令，例如：exec --yes -- 'uname -a'")
    if not args.yes:
        head(READ_ONLY_HINT)
        out(_mask_text(f"$ ssh {target_label(entry)} {command!r}"))
        return 0
    return 0 if show(remote(entry, command)) else 1


def cmd_pull(args) -> int:
    _, entry = load_server(args.server)
    local = Path(args.local).expanduser()
    local.parent.mkdir(parents=True, exist_ok=True)
    remote_path = fix_msys_path(args.remote)
    res = run(scp_cmd(entry) + [scp_target(entry, remote_path), str(local)])
    ok = show(res, "scp 下载")
    if ok:
        out(f"  → 已下载到 {local}（如含凭据，用完请删除）")
    return 0 if ok else 1


def build_backup_script(directory: str, files: list[str]) -> str:
    """生成独立备份脚本；仅接受部署目录内明确列出的普通文件。"""
    if (not directory.startswith("/") or not any(directory.split("/"))
            or any(p in (".", "..") for p in directory.split("/"))
            or any(ord(c) < 32 or ord(c) == 127 for c in directory)):
        raise ValueError("backup --dir 必须是非根目录的绝对路径，不能含 .、.. 或控制字符")
    if not files or len(files) != len(set(files)):
        raise ValueError("backup --files 不能为空或包含重复文件")
    for name in files:
        if (any(p in ("", ".", "..") for p in name.split("/"))
                or name.split("/", 1)[0] == "backups" or "\\" in name or ":" in name
                or any(ord(c) < 32 or ord(c) == 127 for c in name)):
            raise ValueError("backup --files 必须是部署目录内的相对文件路径，不能指向 backups 或包含路径跳转")
    # mktemp 原子创建运行目录；noclobber 独占创建文件。失败目录不删除，且不写 COMPLETE。
    body = "set -eu\numask 077\nD=" + shlex.quote(directory) + "\n"
    body += "set -- " + " ".join(shlex.quote(name) for name in files) + "\n"
    body += r'''
cd -P "$D"
D=$(pwd -P)
check_source() {
  current="$D"
  rest="$1"
  while :; do
    part=${rest%%/*}
    current="$current/$part"
    [ ! -L "$current" ] || { echo 'ERROR: 备份源不能经过符号链接' >&2; return 1; }
    [ "$rest" != "$part" ] || break
    rest=${rest#*/}
  done
  [ -f "$current" ] && [ -r "$current" ] || {
    echo 'ERROR: 请求文件缺失、不可读或不是普通文件' >&2; return 1;
  }
}
for f; do check_source "$f"; done
[ ! -L "$D/backups" ] || { echo 'ERROR: backups 不能是符号链接' >&2; exit 1; }
mkdir -p -- ./backups
[ ! -L "$D/backups" ] || exit 1
B=$(mktemp -d "$D/backups/backup-$(date +%Y%m%d-%H%M%S)-XXXXXXXX")
trap 'rc=$?; if [ "$rc" -ne 0 ]; then printf "INCOMPLETE: %s\n" "$B" >&2; fi' 0
mkdir -- "$B/files"
for f; do
  check_source "$f"
  parent=${f%/*}
  if [ "$parent" != "$f" ]; then (cd "$B/files"; mkdir -p -- "./$parent"); fi
  (set -C; cat -- "$D/$f" > "$B/files/$f")
  chmod 600 -- "$B/files/$f"
  touch -r "$D/$f" -- "$B/files/$f"
  cmp -s -- "$D/$f" "$B/files/$f" || {
    echo 'ERROR: 复制结果不一致，源文件可能正在变化' >&2; exit 1;
  }
done
(set -C; cd "$B/files"; md5sum -- "$@" > ../manifest.md5)
(cd "$B/files"; md5sum -c ../manifest.md5)
cat -- "$B/manifest.md5"
(set -C; printf 'files=%s\n' "$#" > "$B/COMPLETE")
printf 'BACKUP_DIR: %s\nMANIFEST: %s/manifest.md5\n' "$B" "$B"
'''
    return "sh -c " + shlex.quote(body)


def cmd_backup(args) -> int:
    try:
        script = build_backup_script(fix_msys_path(args.dir), args.files)
    except ValueError as exc:
        out(f"ERROR: {exc}")
        return 1
    _, entry = load_server(args.server)
    if not args.yes:
        head(READ_ONLY_HINT)
        out(_mask([f"$ ssh {target_label(entry)} {script!r}"])[0])
        return 0
    head("备份")
    ok = show(remote(entry, script), "备份")
    if ok:
        out("  → 记录 BACKUP_DIR 与 manifest.md5；仅使用有 COMPLETE 且校验通过的备份。")
        out("  → 回滚源为 <BACKUP_DIR>/files/<原相对路径>；停写后按清单恢复并验证，见 04-备份与回滚.md。")
    return 0 if ok else 1


def push_paths(name: str, stamp: str, *, run_id: str | None = None,
               local_tmp: Path | None = None, remote_tmp: str = "/tmp") -> dict:
    """只计算路径，不写磁盘；包名不是隔离标识，每次调用的 UUID 才是。"""
    import uuid
    run_id = run_id or uuid.uuid4().hex
    if not re.fullmatch(r"[a-f0-9]{32}", run_id):
        raise ValueError("push run_id 必须是 32 位十六进制标识")
    name = re.sub(r"[^a-z0-9._-]+", "-", name.lower()).strip(".-")[:48] or "push"
    stamp = re.sub(r"[^a-zA-Z0-9._-]+", "-", stamp).strip(".-")[:32] or "src"
    local_parent = (local_tmp or Path(tempfile.gettempdir())).resolve()
    local = local_parent / f"altwf-push-{run_id}"
    remote_root = f"{remote_tmp.rstrip('/')}/altwf-push-{run_id}"
    filename = f"{name}-{stamp}-{run_id}.tgz"
    return {"run_id": run_id, "local_parent": local_parent, "local_root": local, "tarball": local / filename,
            "remote_root": remote_root, "remote_tarball": f"{remote_root}/{filename}",
            "staging": f"{remote_root}/stage-{run_id}",
            "snapshot": f"{remote_root}/before-{run_id}.tgz"}


def push_remote_header(plan: dict) -> str:
    run_id, root = plan["run_id"], plan["remote_root"]
    if (not re.fullmatch(r"[a-f0-9]{32}", run_id) or not posixpath.isabs(root)
            or posixpath.normpath(root) != root or posixpath.basename(root) != f"altwf-push-{run_id}"
            or plan["staging"] != f"{root}/stage-{run_id}"
            or plan["snapshot"] != f"{root}/before-{run_id}.tgz"
            or plan["remote_tarball"] != f"{root}/{plan['tarball'].name}"
            or not plan["tarball"].name.endswith(f"-{run_id}.tgz")):
        raise ValueError("远端推送临时路径与运行标识不匹配")
    return ("set -eu\numask 077\n" + "\n".join(
        f"{key}={shlex.quote(str(plan[field]))}" for key, field in
        (("RUN", "run_id"), ("R", "remote_root"), ("P", "remote_tarball"),
         ("S", "staging"), ("SNAP", "snapshot"))) + "\n")


def push_owned_check() -> str:
    return '''owned || { echo 'ERROR: 推送目录不属于本次运行' >&2; exit 1; }
'''


PUSH_FILE_CHECKS = r'''
present() { [ -e "$1" ] || [ -L "$1" ]; }
plain_file() { [ ! -L "$1" ] && [ -f "$1" ]; }
owned() {
  [ ! -L "$R" ] && [ -d "$R" ] && [ "$(cd -P "$R" && pwd -P)" = "$R" ] &&
  plain_file "$R/owner" && [ "$(cat "$R/owner")" = "$RUN" ]
}
remove_file() {
  present "$1" || return 0
  if ! owned || ! plain_file "$1" || ! rm -- "$1" || present "$1"; then
    echo "ERROR: 临时文件未能安全清理：$1" >&2
    return 1
  fi
}
'''


def build_push_prepare(plan: dict) -> str:
    body = push_remote_header(plan) + '''mkdir -- "$R"
if ! (set -C; printf '%s\\n' "$RUN" > "$R/owner"); then
  rmdir -- "$R" || :
  exit 1
fi
'''
    return "sh -c " + shlex.quote(body)


def build_push_cleanup(plan: dict) -> str:
    """只清本次有 owner 标记的临时路径；完整快照留供回滚。"""
    body = push_remote_header(plan) + PUSH_FILE_CHECKS + '''if ! present "$R"; then exit 0; fi
''' + push_owned_check() + '''if ! mkdir -- "$R/applying"; then
  echo 'ERROR: 本次远程同步仍在运行或异常中断，未清理其临时目录' >&2
  exit 1
fi
owner_created=0
remove_root=0
finish_cleanup() {
  rc=$?
  trap - 0
  if [ ! -L "$R/applying" ] && [ ! -L "$R/applying/cleanup-$RUN" ] && [ -d "$R/applying/cleanup-$RUN" ]; then
    rmdir -- "$R/applying/cleanup-$RUN" && rmdir -- "$R/applying" || rc=1
  elif [ "$owner_created" = 0 ] && [ ! -L "$R/applying" ]; then
    rmdir -- "$R/applying" || rc=1
  else
    echo 'ERROR: 清理门的所有者已改变，未释放' >&2
    rc=1
  fi
  if [ "$remove_root" = 1 ] && [ "$rc" = 0 ]; then rmdir -- "$R" || rc=1; fi
  exit "$rc"
}
trap finish_cleanup 0
trap 'exit 129' 1
trap 'exit 130' 2
trap 'exit 143' 15
mkdir -- "$R/applying/cleanup-$RUN"
owner_created=1
remove_file "$P"
# 只由创建 stage 的同步进程清理。遗留目录可能从未被本次 mkdir 成功创建。
if present "$S"; then
  echo "ERROR: 遗留暂存目录无法确认归属，已保留：$S" >&2
  exit 1
fi
if present "$R/snapshot.ready" || present "$SNAP"; then
  plain_file "$R/snapshot.ready" && plain_file "$SNAP" &&
    [ "$(cat "$R/snapshot.ready")" = "$RUN" ] || {
      echo "ERROR: 快照或标记异常，已保留：$R" >&2; exit 1;
    }
  printf 'SNAPSHOT_RETAINED: %s\\n' "$SNAP"
else
  remove_file "$R/owner"
  remove_root=1
fi
'''
    return "sh -c " + shlex.quote(body)


def build_push_apply(plan: dict, dest: str, excludes: list[str], *, rollback: bool = False) -> str:
    """快照/同步和回滚共用同一目标锁；失败也只释放本次持有的锁。"""
    rsync_ex = " ".join(f"--exclude={shlex.quote('/' + p)}" for p in excludes)
    snap_ex = " ".join(f"--exclude={shlex.quote('./' + p)}" for p in excludes)
    body = push_remote_header(plan) + PUSH_FILE_CHECKS + push_owned_check()
    body += "D=" + shlex.quote(dest) + "\n"
    body += r'''
command -v rsync >/dev/null || { echo 'ERROR: 服务器缺少 rsync' >&2; exit 4; }
if [ ! -d "$D" ]; then mkdir -p -- "$D"; fi
D=$(cd -P "$D" && pwd -P)
LOCK="$D.altwf-push-lock"
locked=0
owner_created=0
stage_created=0
stage_id=
partial_snapshot=0
active_created=0
active_owner_created=0
remove_stage() {
  present "$S" || return 0
  owned && [ ! -L "$R/applying" ] && [ ! -L "$R/applying/apply-$RUN" ] &&
    [ -d "$R/applying/apply-$RUN" ] && [ ! -L "$S" ] && [ -d "$S" ] &&
    [ "$(cd -P "$S" && pwd -P)" = "$S" ] && [ -n "$stage_id" ] &&
    [ "$(stat -c '%d:%i' -- "$S")" = "$stage_id" ] || return 1
  # rsync -a 允许项目中有符号链接。检查和删除均不解引用，链接目标可以位于项目外。
  links=$(find -P "$S" -type l -print -quit) || return 1
  if [ -n "$links" ]; then echo '暂存目录含符号链接，仅移除链接本身。'; fi
  rm -r -- "$S" && ! present "$S"
}
finish() {
  rc=$?
  trap - 0
  if [ "$stage_created" = 1 ] && ! remove_stage; then
    echo "ERROR: 暂存目录未能安全清理：$S" >&2
    [ "$rc" != 0 ] || rc=1
  fi
  if [ "$partial_snapshot" = 1 ] && ! present "$R/snapshot.ready"; then
    remove_file "$SNAP" || { [ "$rc" != 0 ] || rc=1; }
  fi
  if [ "$active_created" = 1 ]; then
    if [ ! -L "$R/applying" ] && [ ! -L "$R/applying/apply-$RUN" ] && [ -d "$R/applying/apply-$RUN" ]; then
      rmdir -- "$R/applying/apply-$RUN" && rmdir -- "$R/applying" || rc=1
    elif [ "$active_owner_created" = 0 ] && [ ! -L "$R/applying" ]; then
      rmdir -- "$R/applying" || rc=1
    else
      echo 'ERROR: 同步门的所有者已改变，未释放' >&2
      rc=1
    fi
  fi
  if [ "$locked" = 1 ]; then
    if [ ! -L "$LOCK" ] && [ ! -L "$LOCK/owner-$RUN" ] && [ -d "$LOCK/owner-$RUN" ]; then
      rmdir -- "$LOCK/owner-$RUN" && rmdir -- "$LOCK" || rc=1
    elif [ "$owner_created" = 0 ] && [ ! -L "$LOCK" ]; then
      rmdir -- "$LOCK" || rc=1
    else
      echo 'ERROR: 锁的所有者已改变，未删除锁' >&2
      rc=1
    fi
  fi
  exit "$rc"
}
trap finish 0
trap 'exit 129' 1
trap 'exit 130' 2
trap 'exit 143' 15
if ! mkdir -- "$LOCK"; then
  echo 'ERROR: 同一目标已有推送/回滚或残留锁；未同步，不自动抢锁' >&2
  exit 75
fi
locked=1
mkdir -- "$LOCK/owner-$RUN"
owner_created=1
mkdir -- "$R/applying"
active_created=1
mkdir -- "$R/applying/apply-$RUN"
active_owner_created=1
'''
    body += push_owned_check()
    if rollback:
        body += '''plain_file "$SNAP" && plain_file "$R/snapshot.ready" && [ "$(cat "$R/snapshot.ready")" = "$RUN" ] || {
  echo 'ERROR: 没有已完成的代码快照，不能回滚' >&2; exit 1;
}
S=$(mktemp -d "$R/rollback-$RUN-XXXXXXXX")
PACKAGE="$SNAP"
'''
    else:
        body += f'''plain_file "$P" || {{ echo 'ERROR: 上传包缺失或为链接' >&2; exit 1; }}
if present "$SNAP" || present "$R/snapshot.ready"; then
  echo 'ERROR: 快照位置已占用，未覆盖' >&2; exit 1
fi
set -C
exec 3>"$SNAP"
set +C
partial_snapshot=1
tar czf - {snap_ex} -C "$D" . >&3
exec 3>&-
(set -C; printf '%s\\n' "$RUN" > "$R/snapshot.ready")
partial_snapshot=0
printf 'SNAPSHOT_READY: %s\\n' "$SNAP"
mkdir -- "$S"
PACKAGE="$P"
'''
    body += f'''stage_created=1
stage_id=$(stat -c '%d:%i' -- "$S")
tar xzf "$PACKAGE" -C "$S"
rsync -a --delete {rsync_ex} "$S/" "$D/"
printf 'SYNCED: %s\\n' "$D"
'''
    return "sh -c " + shlex.quote(body)


def cleanup_push_local(plan: dict) -> None:
    """只删除本次打包文件及已空的目录，遇到未知内容或重解析点则保留并报错。"""
    import stat

    def linked(info):
        return stat.S_ISLNK(info.st_mode) or (
            getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))

    root, package = plan["local_root"], plan["tarball"]
    if (root != plan["local_parent"].resolve() / f"altwf-push-{plan['run_id']}"
            or package.parent != root or package.name != posixpath.basename(plan["remote_tarball"])
            or not package.name.endswith(f"-{plan['run_id']}.tgz")):
        raise ValueError("本机临时文件不属于本次推送")
    try:
        info = root.lstat()
    except FileNotFoundError:
        return
    if linked(info) or not stat.S_ISDIR(info.st_mode) or root.resolve() != root:
        raise ValueError("本机临时目录边界或所有权已改变，拒绝删除")
    try:
        member = package.lstat()
    except FileNotFoundError:
        pass
    else:
        if linked(member) or not stat.S_ISREG(member.st_mode) or package.resolve() != package:
            raise ValueError("本机临时包已被替换，拒绝删除")
        package.unlink()
    if os.path.lexists(package) or any(root.iterdir()):
        raise OSError(f"本机暂存目录仍有文件，已保留：{root}")
    root.rmdir()
    if os.path.lexists(root):
        raise OSError(f"本机暂存目录清理失败：{root}")


def cmd_push(args) -> int:
    server_name, entry = load_server(args.server)
    dest = check_remote_dest(fix_msys_path(args.dest), args.allow_shallow_dest)
    src = Path(args.src).expanduser().resolve()
    if not src.is_dir():
        die(f"--src 不是目录：{src}")
    excludes = list(DEFAULT_EXCLUDES) + list(args.exclude or [])
    cleaned = [p[2:] if p.startswith("./") else p.lstrip("/") for p in excludes]
    plan = push_paths(args.name or src.name, args.stamp)
    tarball = plan["tarball"]
    tar_cmd = ["tar", "czf", str(tarball), "-C", str(src)]
    tar_cmd += [f"--exclude=./{p}" for p in cleaned]
    tar_cmd.append(".")
    sync = build_push_apply(plan, dest, cleaned)
    rollback = build_push_apply(plan, dest, cleaned, rollback=True)

    head("计划")
    out(f"  运行 {plan['run_id']}")
    out(f"  本机 {src}")
    out(f"  目标 {target_label(entry)}:{dest}")
    out(f"  排除 {', '.join(excludes)}（服务器端同名文件保留不删）")
    out(f"  快照 {plan['snapshot']}（只在 snapshot.ready 标记完成后可用）")
    if not args.yes:
        head(READ_ONLY_HINT)
        out("  1) " + " ".join(tar_cmd))
        out(f"  2) 创建本次远程目录，再 scp → {plan['remote_tarball']}")
        out(f"  3) 对规范化目标目录取独占锁 → 快照 → 同步；锁忙则失败，不等待或抢锁")
        return 0

    local_created = remote_attempted = remote_created = False
    status = 1
    try:
        plan["local_root"].mkdir(mode=0o700)
        local_created = True
        head("1/3 打包")
        if not show(run(tar_cmd), "tar"):
            return 1
        out(f"  → {tarball} ({tarball.stat().st_size} bytes)")
        remote_attempted = True
        if not show(remote(entry, build_push_prepare(plan)), "创建本次远程目录"):
            return 1
        remote_created = True
        head("2/3 上传")
        if not show(run(scp_cmd(entry) + [str(tarball), scp_target(entry, plan["remote_tarball"])]), "scp 上传"):
            return 1
        head("3/3 锁定目标、快照并同步")
        status = 0 if show(remote(entry, sync), "rsync") else 1
    finally:
        if remote_created:
            try:
                if not show(remote(entry, build_push_cleanup(plan)), "清理本次远程临时文件"):
                    status = 1
                    out(f"本次远程目录可能残留，请核实：{plan['remote_root']}")
            except (OSError, KeyboardInterrupt):
                status = 1
                out(f"未能确认远程清理，请核实：{plan['remote_root']}")
            out("代码回滚命令（会校验完成标记并取得同一目标锁）：")
            out(f"  python scripts/server.py --server {server_name} exec --yes -- {shlex.quote(rollback)}")
        elif remote_attempted:
            out(f"未确认创建本次远程目录，未自动删除；如有残留请核实：{plan['remote_root']}")
        if local_created:
            try:
                cleanup_push_local(plan)
            except (OSError, ValueError) as exc:
                status = 1
                out(f"未能安全清理本机临时目录，请核实：{plan['local_root']}（{exc}）")
    if status == 0:
        out("后续：安装/重启/验证；这些步骤不在 push 的同步锁内，见 02-部署与更新.md。")
    return status


# ---------------------------------------------------------------- 入口

def main(argv: list[str] | None = None) -> int:
    _SENSITIVE.clear()
    _USERS.clear()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    server_help = ("private/secrets.json 里的服务器条目名；只有一个服务器条目时可省略，"
                   "有多个时必须指定。写在子命令前后均可")
    parser = argparse.ArgumentParser(description="服务器运维封装（只读优先，写操作需 --yes）")
    parser.add_argument("--server", dest="server_before", default=None, action=ServerSelection, help=server_help)
    # 子命令也接受 --server；SUPPRESS 保证子命令里没写时不会覆盖主命令上的值
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--server", default=argparse.SUPPRESS, action=ServerSelection, help=server_help)
    sub = parser.add_subparsers(dest="subcommand", required=True)

    def add(name, **kw):
        return sub.add_parser(name, parents=[common], **kw)

    add("list", help="离线：列出服务器条目、连接模式与配置状态").set_defaults(func=cmd_config)
    add("check", help="离线：检查全部或指定服务器配置").set_defaults(func=cmd_config)
    add("doctor", help="只读：本机依赖 + 连通性 + 服务器基线").set_defaults(func=cmd_doctor)
    add("ps", help="只读：容器列表").set_defaults(func=cmd_ps)

    p = add("health", help="只读：curl 本机端口的 /health")
    p.add_argument("--port", type=int, default=8787)
    p.add_argument("--path", default="/health")
    p.add_argument("--timeout", type=int, default=5)
    p.set_defaults(func=cmd_health)

    p = add("logs", help="只读：容器日志尾部")
    p.add_argument("--container", required=True)
    p.add_argument("--tail", type=int, default=100)
    p.add_argument("--since", default="")
    p.set_defaults(func=cmd_logs)

    p = add("exec", help="在服务器执行命令（需 --yes）")
    p.add_argument("--yes", action="store_true")
    p.add_argument("remote_command", nargs=argparse.REMAINDER, metavar="-- 命令")
    p.set_defaults(func=cmd_exec)

    p = add("pull", help="只读：把服务器文件拉回本机")
    p.add_argument("--remote", required=True)
    p.add_argument("--local", required=True)
    p.set_defaults(func=cmd_pull)

    p = add("backup", help="备份部署目录下的文件（需 --yes）")
    p.add_argument("--yes", action="store_true")
    p.add_argument("--dir", required=True, help="部署目录（备份写到 <dir>/backups/）")
    p.add_argument("--files", nargs="+", required=True, help="相对 --dir 的文件列表")
    p.set_defaults(func=cmd_backup)

    p = add("push", help="打包本机目录并同步到服务器（需 --yes）")
    p.add_argument("--yes", action="store_true")
    p.add_argument("--src", required=True, help="本机项目目录")
    p.add_argument("--dest", required=True, help="服务器目标目录（会被 --delete 同步）")
    p.add_argument("--exclude", action="append", default=[], help="额外排除模式（可重复）")
    p.add_argument("--name", default="", help="包名（默认取目录名）")
    p.add_argument("--stamp", default="src", help="包名后缀，便于区分多次推送")
    p.add_argument("--allow-shallow-dest", action="store_true", help="允许少于 3 级的目标目录")
    p.set_defaults(func=cmd_push)

    args = parser.parse_args(argv)
    after = getattr(args, "server", None)
    if args.server_before and after and args.server_before != after:
        parser.error("子命令前后的 --server 不一致，拒绝选择目标")
    args.server = after or args.server_before
    try:
        return args.func(args)
    except ConfigError as exc:
        out(f"ERROR: {exc}")
        return 1
    except KeyboardInterrupt:
        out("已中断")
        return 130


if __name__ == "__main__":
    sys.exit(main())
