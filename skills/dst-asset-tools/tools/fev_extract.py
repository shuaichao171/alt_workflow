#!/usr/bin/env python3
"""fev_extract — .fev 声音工程解析（功能 11/12）。用法:
  python fev_extract.py input.fev [--json OUT.json] [--fdp OUT.fdp]
默认打印项目名/类别/事件组/波形引用摘要；--fdp 生成 FMOD Designer 工程骨架 XML。
输入与各输出必须是不同文件；全部产物生成成功后，逐个暂存、刷新并替换独立旧输出。
输出符号链接替换其目录项，不写原目标；多文件 I/O 失败可能留下部分已更新产物，
不保证跨文件、并发路径替换或断电事务。
"""
import argparse
import json
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'code'))
import fev
from cli_output import check_output_identities, write_bytes_atomic


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('input', type=Path)
    parser.add_argument('--json', type=Path, dest='json_output')
    parser.add_argument('--fdp', type=Path, dest='fdp_output')
    args = parser.parse_args(argv)
    src = args.input
    destinations = [path for path in (args.json_output, args.fdp_output) if path is not None]
    written = []
    try:
        preflight = lambda: check_output_identities(src, destinations)
        preflight()
        summary = fev.extract(str(src))
        outputs = []
        if args.json_output is not None:
            outputs.append((args.json_output, json.dumps(summary, ensure_ascii=False, indent=1).encode('utf-8')))
        if args.fdp_output is not None:
            outputs.append((args.fdp_output, fev.to_fdp_skeleton(summary).encode('utf-8')))
        for destination, data in outputs:
            write_bytes_atomic(destination, data, preflight=preflight)
            written.append(destination)
    except (OSError, ValueError, TypeError, struct.error, OverflowError) as error:
        print(f'fev_extract: {error}', file=sys.stderr)
        if written:
            print('outputs already updated: ' + ', '.join(map(str, written)), file=sys.stderr)
        return 1
    print(f'project: {summary.get("project")!r}')
    print(f'objects: {summary.get("objects")}  names: {len(summary.get("names", []))}')
    cats = summary.get('categories') or []
    print(f'categories: {", ".join(c[:24] for c in cats[:12])}{"..." if len(cats) > 12 else ""}')
    wfs = [n for n in summary.get('names', []) if n.endswith(('.wav', '.mp3', '.ogg'))]
    print(f'waveform refs: {len(wfs)}')
    for w in wfs[:8]:
        print(f'  {w}')
    if len(wfs) > 8:
        print(f'  ... (+{len(wfs) - 8})')
    for out in written:
        print(f'-> {out}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
