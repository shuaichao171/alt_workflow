#!/usr/bin/env python3
"""fsb_extract — .fsb 音库提取（功能 9/10）。用法:
  python fsb_extract.py input.fsb [输出目录] [--list]
按 bank 格式自动分发：Vorbis->.ogg / PCM*->.wav / MPEG->.mp3。
音轨名扁平化为安全文件名；拒绝输出路径中的链接以及覆盖已有文件。
提取期间不要并发改名或替换输出目录及其祖先；本工具不提供目录事务隔离。
"""
import argparse
import os
import re
import stat
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'code'))
from fsb import FsbBank, FORMAT_NAMES


def stream_filename(stream, extension):
    """音轨名只作文件名，不作路径；跨平台遵守 Windows 文件名限制。"""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]', '_', stream.name or 'stream')
    name = name.rstrip('. ') or 'stream'
    # 为序号、扩展名预留空间；同名或截断后的音轨仍由原始序号区分。
    name = name.encode('utf-8')[:160].decode('utf-8', 'ignore').rstrip('. ') or 'stream'
    return f'{stream.index:03d}_{name}.{extension}'


def reject_links(path):
    """不先 resolve，以免掩盖符号链接或 Windows junction/reparse point。"""
    for part in (path, *path.parents):
        try:
            info = part.lstat()
        except FileNotFoundError:
            continue
        if (stat.S_ISLNK(info.st_mode)
                or getattr(info, 'st_file_attributes', 0)
                & getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0x400)):
            raise ValueError(f'Output path contains a link or reparse point: {part}')


def check_target(root, target):
    reject_links(target)
    if target.parent != root or target.resolve().parent != root:
        raise ValueError('Output file escapes the extraction directory')
    if os.path.lexists(target):
        raise ValueError(f'Output already exists; choose another directory: {target.name}')


def extract(src, out, listing=False):
    """提取时输出目录及祖先须保持不变；排他创建只保护目标文件不被覆盖。"""
    data = src.read_bytes()
    b = FsbBank.parse(data)
    kind = FORMAT_NAMES.get(b.format, str(b.format))
    print(f'{src.name}: {b.num_streams} streams, format={kind}, trailing={b.trailing}B')
    if listing:
        for s in b.streams:
            print(f'  [{s.index}] {s.name} {s.sample_rate}Hz ch={s.channels} '
                  f'{s.num_samples}sm {s.size}B crc={s.vorbis_crc32}')
        return 0
    out = Path(os.path.abspath(out))
    reject_links(out)
    out.mkdir(parents=True, exist_ok=True)
    reject_links(out)
    out = out.resolve(strict=True)
    if b.format not in (1, 2, 3, 4, 5, 11, 15):
        for s in b.streams:
            print(f'  skip [{s.index}] unsupported format {kind}')
        return 0
    ext = {15: 'ogg', 11: 'mp3'}.get(b.format, 'wav')
    targets = [(s, out / stream_filename(s, ext)) for s in b.streams]
    # 先检查全部目标，避免稍后的已有文件冲突造成半批输出。
    for _, fn in targets:
        check_target(out, fn)
    for s, fn in targets:
        if b.format == 15:
            blob = b.to_ogg(s, data)
        elif b.format == 11:
            blob = b.to_mp3(s, data)
        elif b.format in (1, 2, 3, 4, 5):
            blob = b.to_wav(s, data)
        check_target(out, fn)
        # 排他创建也拒绝预检之后出现的文件或链接，不允许静默覆盖。
        with fn.open('xb') as stream:
            stream.write(blob)
        print(f'  {fn.name} ({len(blob)}B)')
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', type=Path)
    parser.add_argument('output', type=Path, nargs='?')
    parser.add_argument('--list', action='store_true', help='仅列清单，不写入输出目录')
    args = parser.parse_args(argv)
    try:
        return extract(args.input, args.output or args.input.with_suffix(''), args.list)
    except (ValueError, OSError) as error:
        print(f'fsb_extract: {error}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
