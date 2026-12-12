#!/usr/bin/env python3
"""只读查看同名动作的各方向、事件与指定帧的图层、矩阵和 Build 挂点。"""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'code'))
from anim_bin import AnimBin
from anim_decompile import _find, read_archive
from build_bin import Build
from klei_hash import klei_hash


def read_clip(path, name, frames=(), build_zip=None):
    archive = read_archive(path)
    anim_path = _find(archive, 'anim.bin')
    if anim_path is None:
        raise ValueError('No anim.bin in input ZIP')
    source = AnimBin.parse(archive[anim_path])
    clips = [(i, a) for i, a in enumerate(source.anims) if a.name == name]
    if not clips:
        raise ValueError(f'Animation not found: {name!r}')
    selected = sorted(set(frames))
    for index, clip in clips:
        for frame in selected:
            if not 0 <= frame < len(clip.frames):
                raise ValueError(f'Animation[{index}] {name!r}: frame {frame} out of range')

    # 分列每个可用来源。游戏实际覆盖优先级还要查皮肤和装备代码。
    builds, symbols, names = {}, {}, {}

    def register(label, files, required):
        key = _find(files, 'build.bin')
        if key is None:
            if required:
                raise ValueError('No build.bin in --build-zip')
            return
        build = Build.parse(files[key])
        builds[label] = build.name
        symbols[label] = {s.namehash: s.frames for s in build.symbols}
        names.update(build.hash_table)

    register('embedded', archive, False)
    if build_zip is not None:
        register('external', read_archive(build_zip), True)
    names.update(source.hash_table)
    names = {h: n for h, n in names.items() if klei_hash(n) == h}

    def label(h):
        return names.get(h, f'0x{h:08x}')

    # 只为引用到的素材帧计算一次。真实帧号可能稀疏或被 duration 合并。
    pairs = {(e.symbol_hash, e.frame) for _, a in clips for f in a.frames for e in f.elements}
    matches, unresolved = {}, []
    for h, number in sorted(pairs):
        found = matches[h, number] = {}
        for origin, table in symbols.items():
            hits = [f for f in table.get(h, ()) if f.num <= number < f.num + f.duration]
            if len(hits) > 1:
                raise ValueError(f'{origin}: overlapping frames for {label(h)}:{number}')
            if hits:
                f = hits[0]
                found[origin] = dict(num=f.num, duration=f.duration, size=[f.w, f.h],
                                     center=[f.x, f.y], pivot_px=[f.w / 2 - f.x, f.h / 2 - f.y])
        if symbols and not found:
            why = 'frame_gap' if any(h in table for table in symbols.values()) else 'missing_symbol'
            unresolved.append(dict(symbol=label(h), symbol_hash=h, symbol_frame=number, reason=why))

    def pose(clip, number):
        elements, occurrences = [], Counter()
        # 与反编译器一致，按 z 降序分配 SCML z_index，保留原始下标，重名层不合并。
        ordered = sorted(enumerate(clip.frames[number].elements), key=lambda p: -p[1].z)
        for z_index, (index, e) in enumerate(ordered):
            elements.append(dict(
                index=index, z=e.z, z_index=z_index, layer=label(e.layer_hash),
                layer_hash=e.layer_hash, occurrence=occurrences[e.layer_hash],
                symbol=label(e.symbol_hash), symbol_hash=e.symbol_hash, symbol_frame=e.frame,
                matrix=[[e.a, e.c, e.tx], [e.b, e.d, e.ty]],
                matches=matches[e.symbol_hash, e.frame]))
            occurrences[e.layer_hash] += 1
        return dict(frame=number, elements=elements)

    variants = []
    for index, clip in clips:
        events = [dict(frame=i, event=label(h), event_hash=h)
                  for i, frame in enumerate(clip.frames) for h in frame.events]
        variants.append(dict(index=index, name=clip.name, bank=label(clip.root_hash),
                             root_hash=clip.root_hash, facing=clip.facing, fps=clip.frame_rate,
                             frame_count=len(clip.frames), events=events,
                             poses=[pose(clip, i) for i in selected]))
    return dict(builds=builds, variants=variants, unresolved=unresolved if builds else None)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('input', type=Path, help='含 anim.bin 的 ZIP')
    parser.add_argument('--anim', required=True, help='BIN 中的完整字面名，保留所有同名变体')
    parser.add_argument('--build-zip', type=Path, help='额外的角色 Build ZIP，与内置 Build 分列')
    parser.add_argument('--frame', action='append', type=int, default=[],
                        help='从 0 开始，可以多次指定。省略时只给动作摘要和待查引用')
    args = parser.parse_args(argv)
    try:
        report = read_clip(args.input, args.anim, args.frame, args.build_zip)
        print(json.dumps(report, allow_nan=False))
    except (ValueError, OSError, RuntimeError, zipfile.BadZipFile) as error:
        print(f'action_reference: {error}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
