#!/usr/bin/env python3
"""工作流一致性检查。check_public.py 会一并运行，也可单独运行：

    python scripts/lint_workflow.py

检查项（只报文件名、占位名和条目名，不输出任何值）：
1. Markdown 相对链接指向的文件存在。指向 private/ 的链接按 private.example/ 检查，保证别人克隆后也能打开；
   指向未初始化子模块的链接跳过；代码块里的内容不检查。
2. 公开文件引用到的 private/paths.md 占位名和 private/secrets.json 条目名，在 private.example/ 模板里都有。
   只在 private/ 内部使用的条目不要求进模板。本机没有 private/ 时跳过此项。
3. skills/ 下每个技能都在 skills/INDEX.md 登记，agents/ 下每个子代理都在 agents/INDEX.md 登记。
4. 工程登记表有效，父仓库的公开清单不含本机工程。克隆后无需本机工程即可检查。
"""
import json
import re
import stat
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote

if __package__:
    from . import projects
else:
    import projects

ROOT = Path(__file__).resolve().parents[1]
TEXT_EXTS = {".md", ".py", ".ps1", ".psm1", ".json", ".cs", ".mjs", ".js", ".txt", ".cmd", ".bat", ".sh",
             ".yml", ".yaml", ".toml", ".lua"}
LINK_RE = re.compile(r"\[[^\]\n]*\]\(([^)\s]+)\)")
FENCE_RE = re.compile(r"^(```|~~~)[^\n]*\n.*?^\1", re.M | re.S)
PLACEHOLDER_ROW_RE = re.compile(r"^\| `([A-Z][A-Z0-9_]+)` \|", re.M)


class CheckError(RuntimeError):
    """检查未完成；消息只能包含固定诊断和文件名，不包含文件内容或命令输出。"""


def checked_git(root, *args):
    try:
        result = subprocess.run(["git", "-c", "core.quotepath=off", *args], cwd=root,
                                capture_output=True, text=True, encoding="utf-8", errors="strict")
    except (OSError, UnicodeError):
        raise CheckError("Git 无法执行或输出无法解码，文件清单未完成") from None
    if result.returncode:
        raise CheckError(f"Git 检查失败（退出码 {result.returncode}），未使用不完整输出")
    return result.stdout


def git(*args):
    return checked_git(ROOT, *args)


def file_label(path):
    try:
        return Path(path).relative_to(ROOT).as_posix()
    except ValueError:
        return Path(path).name


def file_stat(path):
    try:
        return path.stat()
    except FileNotFoundError:
        return None
    except OSError:
        raise CheckError(f"无法检查文件状态：{file_label(path)}") from None


def public_files(recurse_submodules=False, *, root=None, exclude_sensitive=True):
    """公开文件（相对路径）：已跟踪 + 未被忽略的未跟踪文件，排除 private/、output/。"""
    root = ROOT if root is None else Path(root)
    candidates = []

    def collect(repo, prefix=""):
        tracked = checked_git(repo, "ls-files", "-z").split("\0")
        untracked = checked_git(repo, "ls-files", "--others", "--exclude-standard", "-z").split("\0")
        # 在读取任何工程内容前拦截强制暂存、意外取消忽略及误登记的嵌套仓库。
        if not prefix and any(name.startswith("projects/") and name != "projects/INDEX.md"
                              and not name.startswith("projects/_template/") for name in tracked + untracked):
            raise CheckError("公开清单出现本机工程。请检查 projects/ 的忽略规则和暂存范围")
        candidates.extend(prefix + name for name in tracked + untracked if name)
        if recurse_submodules:
            for sub in submodule_paths(repo):
                # Uninitialized submodules have no .git marker and remain an explicit optional scope.
                if file_stat(repo / sub / ".git") is not None:
                    collect(repo / sub, prefix + sub + "/")

    collect(root)
    files = []
    for f in dict.fromkeys(candidates):
        if exclude_sensitive and f.startswith(("private/", "output/")):
            continue
        info = file_stat(root / f)
        if info is not None and stat.S_ISREG(info.st_mode):
            files.append(f)
    return files


def read(path):
    try:
        return path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        raise CheckError(f"无法完整读取 UTF-8 文件：{file_label(path)}") from None


def read_bytes(path):
    try:
        return path.read_bytes()
    except OSError:
        raise CheckError(f"无法完整读取文件：{file_label(path)}") from None


def read_json_object(path):
    def unique(pairs):
        obj = {}
        for key, value in pairs:
            if key in obj:
                raise ValueError("duplicate key")
            obj[key] = value
        return obj
    try:
        value = json.loads(read(path), object_pairs_hook=unique)
    except (ValueError, TypeError):
        raise CheckError(f"JSON 格式无效或含重复字段：{file_label(path)}") from None
    if not isinstance(value, dict):
        raise CheckError(f"JSON 顶层必须是对象：{file_label(path)}")
    return value


def submodule_paths(root=None):
    root = ROOT if root is None else Path(root)
    gm = root / ".gitmodules"
    if file_stat(gm) is None:
        return []
    # 由 Git 解析引号、注释和转义；正则逐行读取会静默遗漏合法子模块路径。
    records = checked_git(root, "config", "--null", "--file", ".gitmodules", "--list").split("\0")
    paths = []
    for record in records:
        key, separator, value = record.partition("\n")
        if re.fullmatch(r"submodule\..+\.path", key):
            if not separator or not value:
                raise CheckError(".gitmodules 中的子模块路径为空")
            paths.append(value)
    for sub in paths:
        target = (root / sub).resolve()
        if target == root.resolve() or not target.is_relative_to(root.resolve()):
            raise CheckError(".gitmodules 中的子模块路径越出仓库或指向仓库自身")
    return paths


def check_links(files):
    problems = []
    subs = submodule_paths()
    for f in files:
        if not f.endswith(".md"):
            continue
        text = FENCE_RE.sub("", read(ROOT / f))
        for m in LINK_RE.finditer(text):
            link = m.group(1).strip("<>")
            if link.startswith("#") or re.match(r"^[A-Za-z][A-Za-z0-9+.-]+:", link):
                continue  # 锚点、URL、mailto
            rel = unquote(link.split("#", 1)[0])
            if not rel:
                continue
            target = ((ROOT / f).parent / rel).resolve()
            try:
                inside = target.relative_to(ROOT)
            except ValueError:
                problems.append(f"{f}：链接 {link} 指向工作流目录之外")
                continue
            parts = inside.parts
            if parts and parts[0] == "private":
                if not ROOT.joinpath("private.example", *parts[1:]).exists():
                    problems.append(f"{f}：链接 {link} 指向 private/ 下模板里没有的文件，别人克隆后打不开"
                                    "（改为正文提及，或在 private.example/ 补模板）")
                continue
            posix = inside.as_posix()
            sub = next((s for s in subs if posix == s or posix.startswith(s + "/")), None)
            if sub and file_stat(ROOT / sub / ".git") is None:
                continue  # 子模块未初始化
            if not target.exists():
                problems.append(f"{f}：链接 {link} 指向的文件不存在")
    return problems


def check_template_coverage():
    priv_paths, priv_secrets = ROOT / "private/paths.md", ROOT / "private/secrets.json"
    ex_paths, ex_secrets = ROOT / "private.example/paths.md", ROOT / "private.example/secrets.json"
    if not (file_stat(priv_paths) and file_stat(priv_secrets)):
        return [], ["本机没有 private/paths.md 或 private/secrets.json，跳过模板覆盖检查"]

    def entry_names(path):
        data = read_json_object(path)
        return {k for k, v in data.items() if not k.startswith("_") and isinstance(v, dict)}

    missing_paths = set(PLACEHOLDER_ROW_RE.findall(read(priv_paths))) - set(PLACEHOLDER_ROW_RE.findall(read(ex_paths)))
    missing_entries = entry_names(priv_secrets) - entry_names(ex_secrets)
    candidates = {**{n: "private.example/paths.md 的占位名" for n in missing_paths},
                  **{n: "private.example/secrets.json 的条目" for n in missing_entries}}
    if not candidates:
        return [], []
    pattern = re.compile(r"(?<![A-Za-z0-9_])(" + "|".join(map(re.escape, sorted(candidates, key=len, reverse=True)))
                         + r")(?![A-Za-z0-9_])")
    hits = {}
    for f in public_files(recurse_submodules=True):
        if f.startswith("private.example/") or Path(f).suffix.lower() not in TEXT_EXTS:
            continue
        for name in set(pattern.findall(read(ROOT / f))):
            hits.setdefault(name, []).append(f)
    problems = []
    for name, files in sorted(hits.items()):
        more = f" 等 {len(files)} 个文件" if len(files) > 1 else ""
        problems.append(f"公开文件引用了 `{name}`（{files[0]}{more}），但{candidates[name]}里没有；"
                        "在模板补占位，或把公开文件里的引用改成通用写法")
    return problems, []


def check_registration():
    problems = []
    try:
        projects.registry(ROOT)
    except (OSError, UnicodeError):
        raise CheckError("无法读取 projects/INDEX.md") from None
    except ValueError as exc:
        problems.append(str(exc))
    skills_index = read(ROOT / "skills/INDEX.md")
    for d in sorted((ROOT / "skills").iterdir()):
        if d.is_dir() and not d.name.startswith("_") and (d / "SKILL.md").exists():
            if f"({d.name}/SKILL.md)" not in skills_index:
                problems.append(f"技能 skills/{d.name}/ 没有在 skills/INDEX.md 登记")
    agents_index = read(ROOT / "agents/INDEX.md")
    for d in sorted((ROOT / "agents").iterdir()):
        if d.is_dir() and not d.name.startswith("_") and (d / "agent.json").exists():
            if f"`{d.name}`" not in agents_index:
                problems.append(f"子代理 agents/{d.name}/ 没有在 agents/INDEX.md 登记")
    return problems


def run():
    """返回 (问题列表, 提示列表)。"""
    files = public_files(recurse_submodules=True)
    if not files:
        raise CheckError("没有取得可检查的公开文件，不能报告通过")
    problems = check_links(files)
    coverage, notes = check_template_coverage()
    problems += coverage
    problems += check_registration()
    return problems, notes


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        problems, notes = run()
    except Exception as exc:
        detail = str(exc) if isinstance(exc, CheckError) else "内部检查错误（" + type(exc).__name__ + "）"
        print(f"[lint_workflow] 检查未完成：{detail}")
        sys.exit(1)
    for note in notes:
        print(f"[lint_workflow] 提示：{note}")
    if problems:
        print("[lint_workflow] 发现问题：")
        for p in problems:
            print(f"  - {p}")
        sys.exit(1)
    print("[lint_workflow] 通过：链接有效、模板覆盖公开引用、技能、子代理与工程索引已检查。")


if __name__ == "__main__":
    main()
