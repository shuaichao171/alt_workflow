# -*- coding: utf-8 -*-
"""把 Origin 项目（.opju/.opj）里的数据和图导出：工作表 → CSV（前三行为长名称/单位/注释），图 → PNG，结构 → info.json。

用法（不要加 -I）:
    python skills/origin-plot/scripts/opju_export.py <项目文件> <输出目录> [--datasets]

--datasets：额外把图中引用的隐藏数据集复制成工作表再导出（用于 ole_extract.py 抽出的内嵌图 .opj）。
源文件不会被修改：脚本先复制一份可写副本给 Origin 打开；成功后删除副本，失败保留诊断。
"""
import argparse, json, os, shutil, sys
from pathlib import Path
from _run_artifacts import RunArtifacts, execute_command, require_com, safe_name

HERE = os.path.dirname(os.path.abspath(__file__))


def main(argv=None, dispatch=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('src')
    ap.add_argument('out')
    ap.add_argument('--datasets', action='store_true')
    a = ap.parse_args(argv)
    out = os.path.abspath(a.out)
    os.makedirs(out, exist_ok=True)
    run = RunArtifacts(out)
    app = None
    expected = []
    try:
        ext = os.path.splitext(a.src)[1].lower()
        work = run.root / ('source' + ext)
        shutil.copyfile(a.src, work)
        os.chmod(work, 0o666)
        inner = run.render(Path(HERE) / '_inner_export.py', OUT=str(run.artifacts), DATASETS=bool(a.datasets))
        if dispatch is None:
            import win32com.client as wc
            dispatch = wc.Dispatch
        app = dispatch('Origin.Application')
        app.Visible = 0
        require_com(app.Load(str(work)), 'Load')
        require_com(app.Execute(execute_command(inner)), 'Execute')
        actual = run.check_status()
        run.validate(['info.json'])
        info = json.loads((run.artifacts / 'info.json').read_text(encoding='utf-8'))
        expected = ['info.json']
        for book in info['books']:
            for sheet in book['sheets']:
                expected.append('csv/%s__%s.csv' % (safe_name(book['name']), safe_name(sheet['name'])))
        for graph in info['graphs']:
            if graph.get('err'):
                raise RuntimeError('图导出失败：%s' % graph['err'])
            expected.append('png/%s.png' % safe_name(graph['name']))
        if len(expected) == 1:
            raise RuntimeError('没有可交付的工作表或图，不能报告导出成功')
        if len(set(expected)) != len(expected) or set(actual) != set(expected):
            raise RuntimeError('info.json 与本次完成产物清单不一致')
        run.validate(expected)
    except Exception:
        run.record_exception('项目导出失败')
    finally:
        if app is not None:
            try:
                require_com(app.Exit(), 'Exit')
            except Exception:
                run.record_exception('关闭本次 Origin 实例失败')
    if not run.errors:
        try:
            run.publish(expected, 'origin_export_result.json')
        except Exception:
            run.record_exception('产物核验或交付失败')
    if not run.errors:
        log_path = run.artifacts / 'export.log'
        if log_path.is_file():
            print(log_path.read_text(encoding='utf-8'))
        for name in expected:
            print('本次产物:', run.out / name)
        print('CSV %d 个，PNG %d 个 → %s' % (sum(n.endswith('.csv') for n in expected),
                                            sum(n.endswith('.png') for n in expected), out))
    return run.finish(not run.errors)


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())
