#!/usr/bin/env python3
"""search_names — 从游戏 scripts.zip / .po 提取资源名（功能 16）。用法:
  python search_names.py scripts.zip|names.po [OUT.json]
提取 prefab/build/bank/skin 名（与应用内嵌正则一致，2130 prefab / 2046 build /
1399 bank 量级），供移植时资源定位与改名核对。

输出不得与输入指向同一文件（含路径别名、硬链接和符号链接）。独立输出可更新，
先在同目录排他暂存并刷新，再替换输出目录项；输出符号链接也按目录项替换，
不改其原指向文件。运行期间不得并发替换输入/输出及其父目录；不提供此类竞态
或断电恢复的文件系统事务保证。
"""
import argparse
import json
import os
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'code'))
import search_index


def check_distinct_output(src, out):
    """Reject lexical/resolved aliases and existing hardlinks to the input."""
    if src.resolve(strict=True) == out.resolve():
        raise ValueError('output must not refer to the input file')
    try:
        same = src.samefile(out)
    except FileNotFoundError:
        # A new output (including a dangling output symlink) has no shared identity.
        same = False
    if same:
        raise ValueError('output must not refer to the input file')


def save_result(src, out, result):
    """Serialize before touching disk; replace one output entry after a durable temp write."""
    data = json.dumps(result, ensure_ascii=False, indent=1).encode('utf-8')
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='wb', prefix='.search_names-', suffix='.tmp',
                                         dir=out.parent, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        # Recheck after scanning/writing, before publishing the completed output.
        check_distinct_output(src, out)
        os.replace(temporary, out)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', type=Path)
    parser.add_argument('output', type=Path, nargs='?')
    args = parser.parse_args(argv)
    src = args.input
    out = args.output or src.with_suffix('.names.json')
    try:
        check_distinct_output(src, out)
        if src.suffix.lower() == '.zip':
            found = search_index.scan_scripts_zip(str(src))
            res = {kind: sorted(names) for kind, names in found.items()}
            summary = [f'{kind}: {len(names)}' for kind, names in sorted(res.items())]
        elif src.suffix.lower() == '.po':
            # Preserve scan_po's ordered pairs, including repeated contexts.
            res = search_index.scan_po(str(src))
            summary = [f'names: {len(res)}']
        else:
            raise ValueError('input must be a .zip or .po file')
        save_result(src, out, res)
    except (OSError, ValueError, TypeError, zipfile.BadZipFile) as error:
        print(f'search_names: {error}', file=sys.stderr)
        return 1
    for line in summary:
        print(line)
    print(f'-> {out}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
