#!/usr/bin/env python3
"""SCML + PNG -> 动画 ZIP（纯 Python，不需要 DMT/krane）。"""
import argparse
import json
from pathlib import Path
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'code'))
from anim_compile import compile_scml_to_zip


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', type=Path, help='SCML 工程文件')
    parser.add_argument('output', type=Path, help='必须不存在的新 ZIP 路径')
    parser.add_argument('--build', dest='build_name', help='覆盖 Build 名称，不修改 bank 或素材路径')
    parser.add_argument('--size-limit', type=int, default=2048, help='图集页上限，16..8192 的 2 次幂')
    parser.add_argument('--pad', type=int, default=4, help='图集间距，0..64 的 4 的倍数')
    parser.add_argument('--format', choices=('dxt5', 'rgba'), default='dxt5', help='默认 DXT5；rgba 用于无损像素验收')
    parser.add_argument('--no-mips', action='store_true', help='仅生成最大 mip')
    parser.add_argument('--json', action='store_true', help='输出 JSON 摘要')
    args = parser.parse_args(argv)
    try:
        result = compile_scml_to_zip(args.input, args.output, size_limit=args.size_limit, pad=args.pad,
                                     texture_format=args.format, mips=not args.no_mips,
                                     build_name=args.build_name)
    except (ValueError, OSError, struct.error, OverflowError) as error:
        print(f'compile_anim: {error}', file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps({'build_name': result.build_name, 'pages': result.pages,
                          'symbols': result.symbols, 'frames': result.frames,
                          'animations': result.anims, 'warnings': result.warnings,
                          'zip_path': str(args.output)}, ensure_ascii=False))
    else:
        print(f'{result.anims} animation(s), {result.symbols} symbol(s), {result.pages} atlas page(s): {args.output}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
