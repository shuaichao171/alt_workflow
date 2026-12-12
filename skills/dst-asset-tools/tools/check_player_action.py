#!/usr/bin/env python3
"""只读验收现有玩家的 30 Hz 纯动作包，按指定动作核对方向及逐帧必需通道。"""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys
import zipfile
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'code'))
from anim_bin import AnimBin
from anim_decompile import read_archive
from klei_hash import klei_hash


def check_action(path, name, facings, *, bank='wilson', frames=None, layers=(),
                 symbols=(), no_events=False):
    """只检查结构和活动引用。其他动作、Build 素材和装备回调须另外核对。"""
    if not name.strip() or not bank.strip():
        raise ValueError('Expected non-empty animation and bank names')
    if not facings or any(not 1 <= mask <= 255 for mask in facings):
        raise ValueError('Expected facing masks in 1..255')
    if len(set(facings)) != len(facings):
        raise ValueError('Duplicate expected facing mask')
    if frames is not None and frames <= 0:
        raise ValueError('Expected a positive frame count')

    # 读完整包校验 CRC，防止把源工程、示意贴图或配件 Build 当成纯 ANIM 交付。
    files = read_archive(path)
    if set(files) != {'anim.bin'}:
        raise ValueError('Expected only anim.bin at ZIP root; check source files, Build or TEX')
    payload = files['anim.bin']
    source = AnimBin.parse(payload)
    clips = [a for a in source.anims if a.name == name]
    if not clips:
        raise ValueError(f'Animation not found: {name!r}')
    root = klei_hash(bank)
    if any(a.root_hash != root for a in clips):
        raise ValueError(f'{name!r}: expected bank {bank!r} for every variant')
    actual = [a.facing for a in clips]
    if sorted(actual) != sorted(facings):
        raise ValueError(f'{name!r}: expected facing {sorted(facings)}, got {sorted(actual)}')

    # 按哈希和出现次数检查。同层多个对象不能压成单一字典项。
    required = []
    for kind, keys in [('layer', layers), ('symbol', symbols)]:
        if keys:
            names = {klei_hash(k): k for k in keys}
            required.append((kind, names, Counter(map(klei_hash, keys))))
    variants = []
    for clip in clips:
        tag = f'{name} facing=0x{clip.facing:02x}'
        count = len(clip.frames)
        if clip.frame_rate != 30:
            raise ValueError(f'{tag}: expected 30 FPS, got {clip.frame_rate}')
        if not count or (frames is not None and count != frames):
            raise ValueError(f'{tag}: expected {frames or "nonzero"} frames, got {count}')
        refs = events = 0
        for index, frame in enumerate(clip.frames):
            if not frame.elements:
                raise ValueError(f'{tag} F{index}: empty frame')
            if no_events and frame.events:
                raise ValueError(f'{tag} F{index}: unexpected animation event')
            refs += len(frame.elements)
            events += len(frame.events)
            for kind, names, needs in required:
                found = Counter(getattr(e, kind + '_hash') for e in frame.elements)
                for key, minimum in needs.items():
                    n = found[key]
                    if n < minimum:
                        raise ValueError(f'{tag} F{index}: {kind} {names[key]!r} needs >= {minimum}, got {n}')
        variants.append(dict(facing=clip.facing, fps=clip.frame_rate, frames=count,
                             seconds=count / clip.frame_rate, elements=refs, events=events))

    other = sorted({a.name for a in source.anims if a.name != name})
    return dict(anim_sha256=hashlib.sha256(payload).hexdigest(), bank=bank, name=name,
                variants=variants, other_animations_unchecked=other)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('input', type=Path, help='根目录只含 anim.bin 的 ZIP')
    parser.add_argument('--anim', required=True, help='实际调用的动作基名，同包其他动作另查')
    parser.add_argument('--bank', default='wilson', help='预期 bank，普通地面玩家默认 wilson')
    parser.add_argument('--facing', required=True, nargs='+', type=lambda n: int(n, 0),
                        help='全部预期方向掩码，支持十进制或 0x 前缀')
    parser.add_argument('--frames', type=int, help='预期每向帧数，不同方向时长不一时省略')
    parser.add_argument('--layers', nargs='+', default=[], help='每帧必需的图层名，重复表示最少出现次数')
    parser.add_argument('--symbols', nargs='+', default=[], help='每帧必需的素材名，重复表示最少出现次数')
    parser.add_argument('--no-events', action='store_true', help='要求没有动画事件')
    args = parser.parse_args(argv)
    try:
        result = check_action(args.input, args.anim, args.facing, bank=args.bank,
                              frames=args.frames, layers=args.layers, symbols=args.symbols,
                              no_events=args.no_events)
        print(json.dumps(result, allow_nan=False))
    except (ValueError, OSError, RuntimeError, zipfile.BadZipFile, zlib.error, EOFError) as exc:
        print(f'check_player_action: {exc}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
