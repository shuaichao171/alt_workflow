#!/usr/bin/env python3
"""工作流一致性检查。check_public.py 会一并运行，也可单独运行：

    python scripts/lint_workflow.py

检查项（只报文件名、占位名和条目名，不输出任何值）：
1. Markdown 相对链接指向的文件存在。指向 private/ 的链接按 private.example/ 检查，保证别人克隆后也能打开；
   指向未初始化子模块的链接跳过；代码块里的内容不检查。
2. 公开文件引用到的 private/paths.md 占位名和 private/secrets.json 条目名，在 private.example/ 模板里都有。
   只在 private/ 内部使用的条目不要求进模板。本机没有 private/ 时跳过此项。
3. skills/ 下每个技能都在 skills/INDEX.md 登记，agents/ 下每个子代理都在 agents/INDEX.md 登记。
"""
import json
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]
TEXT_EXTS = {".md", ".py", ".ps1", ".psm1", ".json", ".cs", ".mjs", ".js", ".txt", ".cmd", ".bat", ".sh",
             ".yml", ".yaml", ".toml", ".lua"}
LINK_RE = re.compile(r"\[[^\]\n]*\]\(([^)\s]+)\)")
FENCE_RE = re.compile(r"^(```|~~~)[^\n]*\n.*?^\1", re.M | re.S)
PLACEHOLDER_ROW_RE = re.compile(r"^\| `([A-Z][A-Z0-9_]+)` \|", re.M)


def git(*args):
    return subprocess.run(["git", "-c", "core.quotepath=off", *args], cwd=ROOT, capture_output=True,
                          text=True, encoding="utf-8", errors="replace").stdout


def public_files(recurse_submodules=False):
    """公开文件（相对路径）：已跟踪 + 未被忽略的未跟踪文件，排除 private/、output/。"""
    tracked = git("ls-files", *(["--recurse-submodules"] if recurse_submodules else [])).splitlines()
    untracked = git("ls-files", "--others", "--exclude-standard").splitlines()
    files = []
    for f in dict.fromkeys(tracked + untracked):
        if f.startswith(("private/", "output/")):
            continue
        if (ROOT / f).is_file():
            files.append(f)
    return files


def read(path):
    try:
        return path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return ""


def submodule_paths():
    gm = ROOT / ".gitmodules"
    return re.findall(r"^\s*path\s*=\s*(.+?)\s*$", read(gm), re.M) if gm.exists() else []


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
            if sub and not any((ROOT / sub).iterdir()):
                continue  # 子模块未初始化
            if not target.exists():
                problems.append(f"{f}：链接 {link} 指向的文件不存在")
    return problems


def check_template_coverage():
    priv_paths, priv_secrets = ROOT / "private/paths.md", ROOT / "private/secrets.json"
    ex_paths, ex_secrets = ROOT / "private.example/paths.md", ROOT / "private.example/secrets.json"
    if not (priv_paths.exists() and priv_secrets.exists()):
        return [], ["本机没有 private/paths.md 或 private/secrets.json，跳过模板覆盖检查"]

    def entry_names(path):
        try:
            data = json.loads(read(path) or "{}")
        except json.JSONDecodeError:
            return set()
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
    problems = check_links(public_files())
    coverage, notes = check_template_coverage()
    problems += coverage
    problems += check_registration()
    return problems, notes


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    problems, notes = run()
    for note in notes:
        print(f"[lint_workflow] 提示：{note}")
    if problems:
        print("[lint_workflow] 发现问题：")
        for p in problems:
            print(f"  - {p}")
        sys.exit(1)
    print("[lint_workflow] 通过：链接有效、模板覆盖公开引用、技能与子代理均已登记。")


if __name__ == "__main__":
    main()
