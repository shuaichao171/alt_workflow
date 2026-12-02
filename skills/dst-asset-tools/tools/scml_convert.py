#!/usr/bin/env python3
"""SCML ↔ 动画 ZIP 的统一入口，共用 compile_anim / decompile_anim 的转换实现。

  python scml_convert.py scml2zip project.scml new.zip [--build BUILD]
  python scml_convert.py zip2scml animation.zip new_project [--name NAME]

两个子命令均支持 --help 查看全部选项；输出必须使用新路径。
"""
import argparse
import sys


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('mode', choices=('scml2zip', 'zip2scml'), help='转换方向')
    # 只分派子命令，其余参数交给各入口的 argparse 严格校验，避免维护两份选项定义。
    selected = parser.parse_args(args[:1])
    if selected.mode == 'scml2zip':
        from compile_anim import main as convert
    else:
        from decompile_anim import main as convert
    return convert(args[1:])


if __name__ == '__main__':
    sys.exit(main())
