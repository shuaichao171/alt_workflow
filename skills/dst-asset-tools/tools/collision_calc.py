#!/usr/bin/env python3
"""collision_calc — 动画帧碰撞盒重算（功能 5，C' 确定性内核）。用法:
  python collision_calc.py anim.bin build.bin [--apply] [--anim NAME]
公式（与应用纯几何内核逐位一致）：每帧 = 全部元素（列向量约定
X=a*x+c*y+tx, Y=b*x+d*y+ty）变换其符号帧顶点界后的并集，取 center/size。
JSON 按动画原始索引输出 index/name/root_hash/facing/quads，保留同名变体。
--anim 按完整字面名称筛选；--apply 全部验证后以同目录临时文件原子替换输入。
原子替换避免普通写入失败截断原文件，不提供外部并发改名/替换的事务隔离。
"""
import argparse
import json
import os
import stat
import struct
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'code'))
import anim_bin
import build_bin


def calc(ab, bd, name=None):
    """返回按原始索引排列的变体记录；缺失或歧义的符号帧拒绝计算。"""
    by_hash = {s.namehash: s for s in bd.symbols}
    if len(by_hash) != len(bd.symbols):
        raise ValueError('Duplicate build symbol hash')
    out = []
    for anim_index, anim in enumerate(ab.anims):
        if name is not None and anim.name != name:
            continue
        quads = []
        for frame_index, fr in enumerate(anim.frames):
            X0 = Y0 = X1 = Y1 = None
            for el in fr.elements:
                sy = by_hash.get(el.symbol_hash)
                context = (f'animation[{anim_index}] {anim.name!r} '
                           f'bank=0x{anim.root_hash:08X} facing=0x{anim.facing:02X} '
                           f'frame[{frame_index}] symbol=0x{el.symbol_hash:08X} '
                           f'symbol_frame={el.frame}')
                if sy is None:
                    raise ValueError(f'{context}: missing build symbol')
                matches = [f for f in sy.frames if f.num <= el.frame < f.num + f.duration]
                if len(matches) != 1:
                    reason = 'missing' if not matches else 'ambiguous'
                    raise ValueError(f'{context}: {reason} build frame interval')
                f = matches[0]
                if f.av_start < 0 or f.av_count < 0 or f.av_start + f.av_count > len(bd.alphaverts):
                    raise ValueError(f'{context}: build vertex range out of bounds')
                vs = [struct.unpack('<6f', v) for v in bd.alphaverts[f.av_start: f.av_start + f.av_count]]
                if not vs:
                    continue
                x0 = min(v[0] for v in vs); x1 = max(v[0] for v in vs)
                y0 = min(v[1] for v in vs); y1 = max(v[1] for v in vs)
                pts = [(el.a * x + el.c * y + el.tx, el.b * x + el.d * y + el.ty)
                       for x, y in ((x0, y0), (x1, y0), (x0, y1), (x1, y1))]
                xs = [p[0] for p in pts]; ys = [p[1] for p in pts]
                X0 = min(xs) if X0 is None else min(X0, min(xs))
                X1 = max(xs) if X1 is None else max(X1, max(xs))
                Y0 = min(ys) if Y0 is None else min(Y0, min(ys))
                Y1 = max(ys) if Y1 is None else max(Y1, max(ys))
            quads.append(((X0 + X1) / 2, (Y0 + Y1) / 2, X1 - X0, Y1 - Y0) if X0 is not None else None)
        out.append({'index': anim_index, 'name': anim.name, 'root_hash': anim.root_hash,
                    'facing': anim.facing, 'quads': quads})
    if name is not None and not out:
        raise ValueError(f'Animation not found: {name!r}')
    return out


def _regular_file(path):
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or
            getattr(info, 'st_file_attributes', 0) & getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0x400)):
        raise ValueError('--apply requires a regular, non-linked anim.bin')
    return info


def _save_atomic(path, original, updated, identity):
    """先暂存并 fsync，再替换；检测到原文件变化时不提交。"""
    def unchanged():
        info = _regular_file(path)
        if (info.st_dev, info.st_ino) != identity or path.read_bytes() != original:
            raise ValueError('anim.bin changed while calculating; refusing to overwrite')
        return info

    info = unchanged()
    if updated == original:
        return
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='wb', dir=path.parent, prefix='.' + path.name + '.',
                                         suffix='.tmp', delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(updated)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, stat.S_IMODE(info.st_mode))
        unchanged()
        os.replace(temporary, path)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('anim_bin', type=Path)
    parser.add_argument('build_bin', type=Path)
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--anim', help='完整动画名称；匹配的所有 bank/facing 变体均处理')
    args = parser.parse_args(argv)
    try:
        info = _regular_file(args.anim_bin) if args.apply else None
        original = args.anim_bin.read_bytes()
        ab = anim_bin.AnimBin.parse(original)
        bd = build_bin.Build.parse(args.build_bin.read_bytes())
        res = calc(ab, bd, args.anim)
        if args.apply:
            n = 0
            for record in res:
                anim = ab.anims[record['index']]
                for frame_index, q in enumerate(record['quads']):
                    if q is not None:
                        fr = anim.frames[frame_index]
                        fr.x, fr.y, fr.w, fr.h = q
                        n += 1
            updated = ab.to_bytes()
            anim_bin.AnimBin.parse(updated)
            _save_atomic(args.anim_bin, original, updated, (info.st_dev, info.st_ino))
            print(f'applied {n} quads -> {args.anim_bin}')
        else:
            print(json.dumps(res, ensure_ascii=False, indent=1))
        return 0
    except (ValueError, OSError, OverflowError, struct.error) as error:
        print(f'collision_calc: {error}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
