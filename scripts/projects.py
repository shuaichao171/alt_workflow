#!/usr/bin/env python3
"""只读查询 projects/INDEX.md，按 ID 验证一个本机工程。不会运行工程代码。"""
import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ID = re.compile(r"[a-z][a-z0-9_-]*")
RESERVED = re.compile(r"con|prn|aux|nul|com[1-9]|lpt[1-9]")


def registry(root):
    """Markdown 表即唯一清单。检查公开索引时无需本机工程。"""
    text = (root / "projects/INDEX.md").read_text(encoding="utf-8-sig")
    entries = {}
    for number, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line.startswith("|"):
            continue
        columns = [cell.strip() for cell in line.strip("|").split("|")]
        if columns[0] == "工程 ID" or all(re.fullmatch(r":?-{3,}:?", c) for c in columns):
            continue
        if len(columns) != 4 or not all(columns):
            raise ValueError(f"工程索引第 {number} 行须有四个非空字段。")
        key, name, purpose, exclude = columns
        ident = key[1:-1]
        if key != f"`{ident}`" or not ID.fullmatch(ident) or RESERVED.fullmatch(ident):
            raise ValueError(f"工程索引第 {number} 行的 ID 无效，请核对反引号和目录名。")
        if ident in entries:
            raise ValueError(f"工程索引第 {number} 行的 ID 重复。")
        entries[ident] = name
    if not entries:
        raise ValueError("工程索引缺少登记行。")
    return entries


def check_entry(root, ident):
    """先查清单，再用登记的 ID 定位。拒绝跳出本机工程目录的链接。"""
    entries = registry(root)
    if ident not in entries:
        raise ValueError("未登记该工程，请核对 projects/INDEX.md。")
    folder = root / "projects" / ident
    if not folder.is_dir():
        raise ValueError("本机缺少该工程，请单独恢复工程文件。克隆工作流只会取得索引和模板。")
    if folder.resolve() != folder:
        raise ValueError("工程目录指向其他位置，请核对本机实际工作区。")
    for name in ("AGENTS.md", "README.md"):
        entry = folder / name
        if not entry.is_file() or entry.resolve() != entry:
            raise ValueError(f"工程根目录缺少有效的 {name}。")
        if not entry.read_text(encoding="utf-8-sig").strip():
            raise ValueError(f"工程入口 {name} 为空。")
    return folder.relative_to(root).as_posix()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="列出登记的工程，不扫描本地目录")
    check = sub.add_parser("check", help="检查一个工程的本地入口")
    check.add_argument("id", help="工程索引第一列的 ID")
    args = parser.parse_args()
    try:
        if args.cmd == "list":
            for ident, name in registry(ROOT).items():
                print(f"{ident}  {name}  projects/{ident}/")
        else:
            folder = check_entry(ROOT, args.id)
            print(f"入口就绪  {folder}/  AGENTS.md、README.md")
    except (OSError, UnicodeError):
        print("无法读取工程索引或入口，请核对文件权限和 UTF-8 编码。", file=sys.stderr)
        return 1
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
