#!/usr/bin/env python3
"""png2tex — PNG -> .tex（功能 7）。用法:
  python png2tex.py input.png [output.tex] [--fmt dxt5|rgb|rgba] [--no-mips] [--no-premultiply]
编码与 ktech 同算法（squish ClusterFit，默认预乘 alpha、生成 mip 链、bottom-up 存储）。
输出不得与输入指向同一文件；独立旧输出用同目录临时文件刷新后替换。
输出符号链接替换其目录项，不写原目标；不保证并发路径替换或断电事务。
"""
import argparse
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'code'))
import ktex
from pngio import read_png
from cli_output import check_output_identities, write_bytes_atomic

FMT = {'dxt5': ktex.FORMAT_DXT5, 'rgb': ktex.FORMAT_RGB888, 'rgba': ktex.FORMAT_RGBA8888}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('input', type=Path)
    parser.add_argument('output', type=Path, nargs='?')
    parser.add_argument('--fmt', choices=FMT, default='dxt5')
    parser.add_argument('--no-mips', action='store_true')
    parser.add_argument('--no-premultiply', action='store_true')
    args = parser.parse_intermixed_args(argv)
    src = args.input
    dst = args.output or src.with_suffix('.tex')
    mips, premul = not args.no_mips, not args.no_premultiply
    try:
        preflight = lambda: check_output_identities(src, [dst])
        preflight()
        w, h, rgba = read_png(str(src))
        t = ktex.KTex.from_rgba(rgba, w, h, fmt=FMT[args.fmt], mips=mips, premultiplied=premul)
        data = t.to_bytes()
        write_bytes_atomic(dst, data, preflight=preflight)
    except (OSError, ValueError, TypeError, struct.error, OverflowError) as error:
        print(f'png2tex: {error}', file=sys.stderr)
        return 1
    print(f'{src.name} -> {dst.name}  {w}x{h} mips={len(t.mips)} premul={premul}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
