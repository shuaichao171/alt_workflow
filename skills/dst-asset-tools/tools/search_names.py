#!/usr/bin/env python3
"""search_names — 从游戏 scripts.zip / .po 提取资源名（功能 16）。用法:
  python search_names.py scripts.zip|names.po [OUT.json]
提取 prefab/build/bank/skin 名（与应用内嵌正则一致，2130 prefab / 2046 build /
1399 bank 量级），供移植时资源定位与改名核对。
"""
import argparse
import json
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'code'))
import search_index


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', type=Path)
    parser.add_argument('output', type=Path, nargs='?')
    args = parser.parse_args(argv)
    src = args.input
    out = args.output or src.with_suffix('.names.json')
    try:
        if src.suffix.lower() == '.zip':
            found = search_index.scan_scripts_zip(str(src))
            res = {kind: sorted(names) for kind, names in found.items()}
            for kind, names in sorted(res.items()):
                print(f'{kind}: {len(names)}')
        elif src.suffix.lower() == '.po':
            # Preserve scan_po's ordered pairs, including repeated contexts.
            res = search_index.scan_po(str(src))
            print(f'names: {len(res)}')
        else:
            raise ValueError('input must be a .zip or .po file')
        out.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding='utf-8')
    except (OSError, ValueError, zipfile.BadZipFile) as error:
        print(f'search_names: {error}', file=sys.stderr)
        return 1
    print(f'-> {out}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
