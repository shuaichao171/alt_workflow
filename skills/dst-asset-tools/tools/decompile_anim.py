#!/usr/bin/env python3
"""动画 ZIP -> SCML + PNG（纯 Python，不需要 DMT/krane）。"""
import argparse
import json
from pathlib import Path
import struct
import sys
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'code'))
from anim_decompile import decompile_zip_to_directory


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', type=Path, help='完整动画 ZIP、纯 Build ZIP 或动画 ZIP')
    parser.add_argument('output', type=Path, help='必须不存在的新工程目录')
    parser.add_argument('--name', dest='out_name', help='输出 SCML 文件名（不含扩展名），不改动画或素材名称')
    parser.add_argument('--build-zip', type=Path, help='动画与素材分离时指定兼容的 Build ZIP')
    parser.add_argument('--missing-images', choices=('error', 'placeholder'), default='error',
                        help='缺图默认失败；placeholder 显式允许透明占位（不会发明原图）')
    parser.add_argument('--json', action='store_true', help='输出 JSON 摘要，便于脚本调用')
    args = parser.parse_args(argv)
    try:
        result = decompile_zip_to_directory(args.input, args.output, build_zip=args.build_zip,
                                           missing_images=args.missing_images, out_name=args.out_name)
    except (ValueError, OSError, struct.error, zipfile.BadZipFile, RuntimeError,
            NotImplementedError) as error:
        print(f'decompile_anim: {error}', file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps({'build_name': result.build_name, 'animations': result.animations,
                          'images': result.images, 'warnings': result.warnings,
                          'output_directory': str(result.output_directory),
                          'scml_path': str(result.scml_path)}, ensure_ascii=False))
    else:
        print(f'{result.animations} animation(s), {result.images} image(s): {result.scml_path}')
        for warning in result.warnings:
            print(f'warning: {warning}', file=sys.stderr)
    return 0


if __name__ == '__main__':
    sys.exit(main())
