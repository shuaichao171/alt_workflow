#!/usr/bin/env python3
"""tex2png — .tex -> PNG（功能 6）。用法:
  python tex2png.py input.tex [output.png] [--mip N] [--raw]
默认解码 mip0 并按 Klei 约定反预乘（ktech PNG 输出等价）；--raw 保留存储像素。
"""
import argparse
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'code'))
import ktex
from pngio import write_png


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('input', type=Path)
    parser.add_argument('output', type=Path, nargs='?')
    parser.add_argument('--mip', type=int, default=0, help='从 0 起的 mip 层号，重复时取最后一个')
    parser.add_argument('--raw', action='store_true', help='保留存储颜色，不反预乘 alpha')
    args = parser.parse_intermixed_args(argv)
    src = args.input
    dst = args.output or src.with_suffix('.png')
    try:
        if args.mip < 0:
            raise ValueError('--mip must be nonnegative')
        t = ktex.KTex.parse(src.read_bytes())
        if args.mip >= len(t.mips):
            raise ValueError(f'--mip {args.mip} out of range: texture has {len(t.mips)} levels')
        w, h = t.mips[args.mip][0], t.mips[args.mip][1]
        rgba = t.decode_mip(args.mip, unpremultiply_alpha=False if args.raw else None)
        write_png(str(dst), w, h, rgba)
    except (ValueError, OSError, struct.error) as error:
        print(f'tex2png: {error}', file=sys.stderr)
        return 1
    print(f'{src.name} -> {dst.name}  {w}x{h} fmt={t.fmt} mips={len(t.mips)}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
