#!/usr/bin/env python3
"""anim_edit — 安全编辑 anim.bin / build.bin / ZIP（纯 Python）。

  python anim_edit.py FILE --list
  python anim_edit.py FILE --rename-anim OLD NEW [--framerate N]
  python anim_edit.py FILE --set-facing NAME MASK
  python anim_edit.py FILE --rename-symbol OLD NEW
  python anim_edit.py FILE --rename-build NEW

二进制动画名按字面匹配，方向仅由 facing 字节承载，不拆解 _up 等后缀。
选项按输入顺序执行。先在内存验证所有操作，再暂存输出并替换原文件；
BIN 同目录的另一个 bin 会联动，ZIP 保留其他成员内容及元数据。
"""
import argparse
import copy
import io
import math
import os
import struct
import sys
import tempfile
import zipfile
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'code'))
import anim_bin
import build_bin
from klei_hash import klei_hash


def load(path):
    path = Path(path)
    if path.suffix.lower() == '.zip':
        original = path.read_bytes()
        with zipfile.ZipFile(io.BytesIO(original)) as archive:
            infos = archive.infolist()
            names = [entry.filename for entry in infos]
            if len(set(names)) != len(names):
                raise ValueError('Duplicate ZIP member names')
            members = {entry.filename: archive.read(entry) for entry in infos}
            return (infos, archive.comment, original), members
    if path.name not in ('anim.bin', 'build.bin'):
        raise ValueError('Input must be anim.bin, build.bin or a ZIP with root bin members')
    members = {path.name: path.read_bytes()}
    sibling = path.with_name('build.bin' if path.name == 'anim.bin' else 'anim.bin')
    if sibling.exists():
        members[sibling.name] = sibling.read_bytes()
    return None, members


def replace_files(updates, expected=None):
    """同目录暂存后替换；配对 BIN 的普通 I/O 失败尝试回滚（不承诺断电事务）。"""
    staged, backups, replaced, keep = {}, {}, [], set()

    def stage(target, payload):
        fd, name = tempfile.mkstemp(prefix='.anim-edit-', dir=target.parent)
        temporary = Path(name)
        try:
            with os.fdopen(fd, 'wb') as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            temporary.chmod(target.stat().st_mode & 0o777)
            return temporary
        except BaseException:
            temporary.unlink(missing_ok=True)
            raise

    try:
        originals = expected if expected is not None else {target: target.read_bytes() for target in updates}
        for target, original in originals.items():
            if target.is_symlink():
                raise ValueError(f'Refusing to replace symbolic link: {target.name}')
            if target.read_bytes() != original:
                raise ValueError(f'Input changed since loading: {target.name}')
        for target, payload in updates.items():
            staged[target] = stage(target, payload)
            backups[target] = stage(target, originals[target])
        for target in originals:
            if target.read_bytes() != originals[target]:
                raise ValueError(f'Input changed during save: {target.name}')
        try:
            for target in updates:
                os.replace(staged[target], target)
                replaced.append(target)
        except OSError as error:
            failed = []
            for target in reversed(replaced):
                try:
                    os.replace(backups[target], target)
                except OSError:
                    keep.add(backups[target])
                    failed.append(str(backups[target]))
            if failed:
                raise OSError('Rollback failed; originals retained at: ' + ', '.join(failed)) from error
            raise
    finally:
        for temporary in [*staged.values(), *backups.values()]:
            if temporary not in keep:
                temporary.unlink(missing_ok=True)


def save(path, archive, members, original_members):
    path = Path(path)
    if archive is not None:
        infos, comment, original = archive
        if members == original_members:
            return  # no-op ZIP 不重压缩，也不改变文件时间。
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w') as output:
            output.comment = comment
            for entry in infos:
                output.writestr(copy.copy(entry), members[entry.filename])
        replace_files({path: buf.getvalue()}, {path: original})
    else:
        expected = {path.with_name(name): payload for name, payload in original_members.items()}
        updates = {path.with_name(name): payload for name, payload in members.items()
                   if payload != original_members[name]}
        replace_files(updates, expected)


class Operation(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        operations = getattr(namespace, self.dest, None)
        if operations is None:
            operations = []
            setattr(namespace, self.dest, operations)
        operations.append((option_string, values))


def parser():
    cli = argparse.ArgumentParser(description=__doc__,
                                  formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument('file', type=Path)
    cli.add_argument('--list', action='store_true', help='只读列出动画和符号')
    for flag, count in [('--rename-anim', 2), ('--framerate', 1), ('--set-facing', 2),
                        ('--rename-symbol', 2), ('--rename-build', 1)]:
        cli.add_argument(flag, nargs=count, action=Operation, dest='operations')
    return cli


def animation_keys(ab):
    return Counter((a.name, a.root_hash, a.facing) for a in ab.anims)


def remap_table(table, old_hash, new_hash, new_name):
    if old_hash not in table:
        return table
    if new_hash != old_hash and new_hash in table:
        raise ValueError('Symbol rename collides with an existing name hash')
    return {new_hash if h == old_hash else h: new_name if h == old_hash else name
            for h, name in table.items()}


def edit(ab, bd, operations):
    messages = []
    for op, values in operations:
        if op in ('--rename-anim', '--framerate', '--set-facing') and ab is None:
            raise ValueError(f'{op} requires anim.bin')
        if op in ('--rename-symbol', '--rename-build') and bd is None:
            raise ValueError(f'{op} requires build.bin')
        before = animation_keys(ab) if ab is not None else Counter()
        if op == '--rename-anim':
            old, new = values
            hits = [a for a in ab.anims if a.name == old]
            if not hits:
                raise ValueError(f'Animation not found: {old!r}')
            if not new:
                raise ValueError('Animation name cannot be empty')
            for anim in hits:
                anim.name = new
            messages.append(f'renamed {len(hits)} anim(s) {old!r} -> {new!r}')
        elif op == '--framerate':
            rate = float(values[0])
            if not math.isfinite(rate) or rate <= 0:
                raise ValueError('Frame rate must be finite and positive')
            for anim in ab.anims:
                anim.frame_rate = rate
            messages.append(f'framerate -> {rate}')
        elif op == '--set-facing':
            name, value = values
            mask = int(value, 16) if value.lower().startswith('0x') else int(value, 10)
            if not 0 <= mask <= 255:
                raise ValueError('Facing mask must be between 0 and 255')
            hits = [a for a in ab.anims if a.name == name]
            if not hits:
                raise ValueError(f'Animation not found: {name!r}')
            for anim in hits:
                anim.facing = mask
            messages.append(f'{name!r} facing=0x{mask:02X}')
        elif op == '--rename-build':
            if not values[0]:
                raise ValueError('Build name cannot be empty')
            old, bd.name = bd.name, values[0]
            messages.append(f'build name {old!r} -> {bd.name!r}')
        elif op == '--rename-symbol':
            old, new = values
            if not new:
                raise ValueError('Symbol name cannot be empty')
            old_hash, new_hash = klei_hash(old), klei_hash(new)
            hits = [symbol for symbol in bd.symbols if symbol.namehash == old_hash]
            if not hits:
                raise ValueError(f'Symbol not found: {old!r}')
            if new_hash != old_hash and any(s.namehash == new_hash for s in bd.symbols):
                raise ValueError('Symbol rename collides with an existing symbol hash')
            bd.hash_table = remap_table(bd.hash_table, old_hash, new_hash, new)
            for symbol in hits:
                symbol.name, symbol.namehash = new, new_hash
            if ab is not None:
                ab.hash_table = remap_table(ab.hash_table, old_hash, new_hash, new)
                for anim in ab.anims:
                    if anim.root_hash == old_hash:
                        anim.root_hash = new_hash
                    for frame in anim.frames:
                        for element in frame.elements:
                            if element.symbol_hash == old_hash:
                                element.symbol_hash = new_hash
            messages.append(f'renamed {len(hits)} symbol(s) {old!r} -> {new!r}')
        if ab is not None:
            for key, count in animation_keys(ab).items():
                if count > max(1, before[key]):
                    raise ValueError('Edit would merge distinct animation variants')
    return messages


def main(argv=None):
    cli = parser()
    args = cli.parse_args(argv)
    if args.list and args.operations:
        cli.error('--list cannot be combined with edits')
    if not args.list and not args.operations:
        cli.error('Choose --list or at least one edit operation')
    try:
        archive, members = load(args.file)
        original_members = members.copy()
        ab = anim_bin.AnimBin.parse(members['anim.bin']) if 'anim.bin' in members else None
        bd = build_bin.Build.parse(members['build.bin']) if 'build.bin' in members else None
        if ab is None and bd is None:
            raise ValueError('No root anim.bin or build.bin in archive')
        if args.list:
            if ab is not None:
                for anim in ab.anims:
                    print(f'anim {anim.name!r} facing=0x{anim.facing:02X} rate={anim.frame_rate} frames={len(anim.frames)}')
            if bd is not None:
                for symbol in bd.symbols:
                    name = symbol.name or bd.hash_table.get(symbol.namehash) or symbol.resolved_name()
                    print(f'symbol {name!r} hash=0x{symbol.namehash:08X} frames={len(symbol.frames)}')
            return 0
        messages = edit(ab, bd, args.operations)
        # 重新解析全部产物，再开始任何落盘；捕获 float32 溢出、无效计数等。
        if ab is not None:
            payload = ab.to_bytes()
            anim_bin.AnimBin.parse(payload)
            members['anim.bin'] = payload
        if bd is not None:
            payload = bd.to_bytes()
            build_bin.Build.parse(payload)
            members['build.bin'] = payload
        save(args.file, archive, members, original_members)
        for message in messages:
            print(message)
        return 0
    except (ValueError, OSError, OverflowError, struct.error, zipfile.BadZipFile,
            zipfile.LargeZipFile, RuntimeError, NotImplementedError) as error:
        print(f'anim_edit: {error}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
