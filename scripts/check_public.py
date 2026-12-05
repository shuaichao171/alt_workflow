#!/usr/bin/env python3
"""公开前检查：确认敏感内容不会被提交或公开，并检查工作流自身的一致性。

    python scripts/check_public.py

检查项（全部通过退出码为 0，否则为 1）：
1. `git status` 中不出现 `private/`、`output/` 下的文件（未跟踪/已暂存/已修改都算）。
2. git 索引未跟踪 `private/`、`output/` 下的文件。
3. `.gitignore` 包含 `private/` 与 `output/`。
4. `private.example/secrets.json` 的值仍是占位（以 `<` 开头或为空）；`PUBLIC_KEYS` 里的公开字段除外。
5. 公开文件（已跟踪文件含子模块，加上未被忽略、还没 `git add` 的新文件）中，不包含
   `private/secrets.json` 的任何已填写值（URL 还会拆出用户信息、主机、路径和密钥类参数分别比对），
   也不包含 `private/paths.md` 里的本机绝对路径。只报字段名，不输出值。
6. 工作流一致性（见 lint_workflow.py）：相对链接、模板覆盖、技能与子代理登记。
"""
import re
import sys
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lint_workflow  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SENSITIVE_DIRS = ("private/", "output/")
# 值本身不敏感、且常以示例形式出现在文档里的字段：不作比对样本，模板里也允许写真实值。
# 其余字段一律视为敏感——新增的凭据字段不用改这里就会被检查。
PUBLIC_KEYS = {"model", "user", "port", "ssh_alias", "purpose", "description", "note"}
# URL 查询参数里按密钥对待的参数名（REALITY 公钥/short id、口令、WS 路径等）
SECRET_QUERY_KEYS = {"pbk", "sid", "password", "pass", "auth", "key", "token", "obfs-password", "path"}
# 公共示例域名，不算私有地址
PUBLIC_HOSTS = ("example.com", "api.openai.com", "localhost", "127.0.0.1")
MIN_LEN = 6  # 过短的值（如 root、22）不作比对样本，避免误报


def git(*args):
    return lint_workflow.checked_git(ROOT, *args)


def walk(obj, path=()):
    """遍历 JSON，产出 (路径元组, 叶子值)。"""
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from walk(v, path + (str(k),))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from walk(v, path + (str(i),))
    else:
        yield path, obj


def leaf_key(path):
    """路径里最后一个非数组下标的键名。"""
    return next((p for p in reversed(path) if not p.isdigit()), "")


def is_placeholder(v):
    return not str(v).strip() or str(v).strip().startswith("<")


def is_public_host(host):
    host = host.lower()
    return any(host == h or host.endswith("." + h) for h in PUBLIC_HOSTS)


def samples_from_value(v):
    """一个已填写值要比对的样本：值本身；URL 再拆出用户信息、主机、路径和密钥类查询参数。"""
    if "://" not in v:
        out = [v]
        if re.match(r"^[A-Za-z]:[\\/]", v):  # Windows 路径两种分隔符都比
            out += [v.replace("\\", "/"), v.replace("/", "\\")]
        return out
    try:
        u = urlsplit(v)
        host = u.hostname or ""
    except ValueError:
        return [v]
    out = []
    if not (host and is_public_host(host)) or u.username:
        out.append(v)  # 公共主机且无用户信息的 URL（如 https://api.openai.com/v1）整体不比
    if u.username:
        out.append(unquote(u.username))
    if u.password:
        out.append(unquote(u.password))
    if host and not is_public_host(host):
        out.append(host)
    path = unquote(u.path).strip("/")
    if path:
        out.append(path)
    for k, vals in parse_qs(u.query).items():
        if k.lower() in SECRET_QUERY_KEYS:
            out += [unquote(x).strip("/") for x in vals]
    return out


def real_secrets():
    """读取 private/ 里已填写的敏感值，返回 [(标签, 值)]（只在本脚本内使用，不输出值）。"""
    values = []
    path = ROOT / "private" / "secrets.json"
    if lint_workflow.file_stat(path):
        for keys, raw in walk(lint_workflow.read_json_object(path)):
            if not isinstance(raw, str) or any(k.startswith("_") for k in keys):
                continue
            if leaf_key(keys) in PUBLIC_KEYS or is_placeholder(raw):
                continue
            label = f"secrets.json 的 {'.'.join(keys)}"
            for s in samples_from_value(raw.strip()):
                if len(s) >= MIN_LEN:
                    values.append((label, s))
    paths = ROOT / "private" / "paths.md"
    if lint_workflow.file_stat(paths):
        # 只比对 Windows 绝对路径（本机路径）；服务器上的通用目录（如宝塔默认目录）不算隐私
        for m in re.finditer(r"^\| `([A-Z0-9_]+)` \|[^|]*\| `([A-Za-z]:[\\/][^`]+)`",
                             lint_workflow.read(paths), re.M):
            for variant in {m.group(2), m.group(2).replace("\\", "/")}:
                if len(variant) >= 8:
                    values.append((f"paths.md 的 {m.group(1)}", variant))
    return values


def public_files():
    """会被公开的文件：已跟踪文件（含子模块）+ 未被忽略的未跟踪新文件。"""
    return lint_workflow.public_files(recurse_submodules=True, root=ROOT, exclude_sensitive=False)


def run_checks():
    problems, notes = [], []

    dirty = [l[3:].strip('"') for l in git("status", "--porcelain").splitlines()
             if any(l[3:].strip('"').startswith(d) for d in SENSITIVE_DIRS)]
    if dirty:
        problems.append("git status 中出现敏感目录文件：\n    " + "\n    ".join(dirty))

    tracked = [l for l in git("ls-files").splitlines() if any(l.startswith(d) for d in SENSITIVE_DIRS)]
    if tracked:
        problems.append("git 已跟踪敏感目录文件：\n    " + "\n    ".join(tracked))

    gitignore = ROOT / ".gitignore"
    text = lint_workflow.read(gitignore)
    for d in SENSITIVE_DIRS:
        if d not in text:
            problems.append(f".gitignore 缺少 {d}")

    tpl = ROOT / "private.example" / "secrets.json"
    for keys, v in walk(lint_workflow.read_json_object(tpl)):
        if not isinstance(v, str) or any(k.startswith("_") for k in keys) or leaf_key(keys) in PUBLIC_KEYS:
            continue
        if not is_placeholder(v):
            problems.append(f"private.example/secrets.json 的 {'.'.join(keys)} 不是占位值（值不回显）")

    secrets = real_secrets()
    files = public_files()
    if not files:
        raise lint_workflow.CheckError("没有取得可检查的公开文件，不能报告通过")
    samples = [(label, value.encode("utf-8")) for label, value in secrets]
    for f in files:
        content = lint_workflow.read_bytes(ROOT / f)
        labels = sorted({label for label, value in samples if value in content})
        if labels:
            problems.append(f"{f} 中包含 {'、'.join(labels)} 的真实值")
    notes.append(f"已完整读取 {len(files)} 个公开文件（含已初始化子模块）")
    if not secrets:
        notes.append("没有可用的私有敏感样本，未验证与真实凭据/路径的匹配")

    lint_problems, lint_notes = lint_workflow.run()
    problems += lint_problems
    notes += lint_notes
    return problems, notes


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        problems, notes = run_checks()
    except Exception as exc:
        detail = str(exc) if isinstance(exc, lint_workflow.CheckError) else "内部检查错误（" + type(exc).__name__ + "）"
        print(f"[check_public] 检查未完成：{detail}")
        sys.exit(1)
    for note in notes:
        print(f"[check_public] 提示：{note}")
    if problems:
        print("[check_public] 发现问题：")
        for p in problems:
            print(f"  - {p}")
        sys.exit(1)
    print("[check_public] 通过：敏感目录未入库、模板为占位值，已检查文件未匹配配置的敏感样本，工作流一致性检查通过。")


if __name__ == "__main__":
    main()
