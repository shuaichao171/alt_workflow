"""只用 mock COM / originpro 与合成文件；禁止依赖真实 Origin。"""
import ast
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(SCRIPTS))
import origin_plot
import opju_export
import _run_artifacts
from _run_artifacts import RunArtifacts


def png(path):
    from PIL import Image
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new('RGB', (4, 4), (30, 80, 120)).save(path)


def constants(path):
    found = {}
    for node in ast.parse(path.read_text(encoding='utf-8')).body:
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            try:
                found[node.targets[0].id] = ast.literal_eval(node.value)
            except (ValueError, TypeError):
                pass
    return found


class FakeCOM:
    def __init__(self, mode='ok', fail=None, raise_at=None):
        self.mode, self.fail, self.raise_at = mode, fail, raise_at
        self.calls = []

    def result(self, method):
        self.calls.append(method)
        if self.raise_at == method:
            raise RuntimeError('synthetic ' + method + ' exception')
        return self.fail != method

    def NewProject(self):
        return self.result('NewProject')

    def Load(self, path):
        self.loaded = Path(path)
        return self.result('Load')

    def Save(self, path):
        result = self.result('Save')
        if self.mode != 'missing_project':
            Path(path).write_bytes(b'synthetic Origin project' if self.mode != 'empty_project' else b'')
        return result

    def Exit(self):
        return self.result('Exit')

    def Execute(self, command):
        ok = self.result('Execute')
        path = Path(command[len('run -pyf "'):-2])
        c = constants(path)
        status = Path(c['STATUS_PATH'])
        if self.mode == 'no_status':
            return ok
        if 'SPEC_PATH' in c:
            spec = json.loads(Path(c['SPEC_PATH']).read_text(encoding='utf-8'))
            output = Path(spec['out_dir'])
            files = [spec['name'] + ('_' + p['name'] if len(spec['panels']) > 1 else '') + '.png'
                     for p in spec['panels']]
        else:
            output = Path(c['OUT'])
            files = ['csv/Book1__Sheet1.csv', 'png/Graph1.png', 'info.json']
            info = {'books': [{'name': 'Book1', 'sheets': [{'name': 'Sheet1'}]}],
                    'graphs': [{'name': 'Graph1'}]}
            if self.mode == 'empty_export':
                info, files = {'books': [], 'graphs': []}, ['info.json']
            (output / 'info.json').write_text(json.dumps(info), encoding='utf-8')
            if 'csv/Book1__Sheet1.csv' in files:
                (output / 'csv').mkdir()
                (output / files[0]).write_text('x,y\nunit,unit\ncomment,comment\n1,2\n', encoding='utf-8')
        for name in files:
            if name.endswith('.png') and self.mode != 'missing_png':
                png(output / name)
                if self.mode == 'bad_png':
                    (output / name).write_bytes(b'corrupt PNG')
        if self.mode == 'wrong_files':
            files = ['unexpected.png']
        status.write_text(json.dumps({'run_id': 'old' if self.mode == 'old_status' else c['RUN_ID'],
                                      'status': 'failed' if self.mode == 'inner_failed' else 'completed',
                                      'artifacts': files}), encoding='utf-8')
        return ok


class RunnerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="origin test O'Brien ")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.spec = self.root / 'spec.json'
        self.spec.write_text(json.dumps({'name': "plot's", 'panels': [
            {'name': 'a', 'series': [{'x': [1, 2], 'y': [3, 4]}]}]}), encoding='utf-8')
        self.source = self.root / "source's.opju"
        self.source.write_bytes(b'original user project')
        self.out = self.root / 'output'
        self.out.mkdir()

    def invoke(self, kind, app, *extra):
        args = [str(self.spec), '--out', str(self.out)] if kind == 'plot' else [str(self.source), str(self.out)]
        output = io.StringIO()
        entry = origin_plot.main if kind == 'plot' else opju_export.main
        with contextlib.redirect_stdout(output):
            code = entry(args + list(extra), dispatch=lambda name: app)
        return code, output.getvalue()

    def assert_failed(self, kind, app):
        before = self.source.read_bytes()
        code, output = self.invoke(kind, app)
        self.assertEqual(code, 1, output)
        self.assertIn('Exit', app.calls)
        self.assertNotIn('本次产物:', output)
        self.assertTrue(list((self.out / '_origin_tmp').glob('*/host_status.json')))
        self.assertFalse((self.out / ('origin_plot_result.json' if kind == 'plot' else 'origin_export_result.json')).exists())
        self.assertEqual(self.source.read_bytes(), before)

    def test_each_com_false_is_failure(self):
        for kind, operation in [('plot', 'NewProject'), ('plot', 'Execute'), ('plot', 'Save'),
                                ('export', 'Load'), ('export', 'Execute'), ('plot', 'Exit'), ('export', 'Exit')]:
            with self.subTest(kind=kind, operation=operation):
                self.assert_failed(kind, FakeCOM(fail=operation))

    def test_com_exception_and_exit_exception_retain_diagnostics(self):
        for kind, operation in [('plot', 'Execute'), ('export', 'Load'), ('plot', 'Exit'), ('export', 'Exit')]:
            with self.subTest(kind=kind, operation=operation):
                self.assert_failed(kind, FakeCOM(raise_at=operation))

    def test_missing_or_wrong_status_and_inner_failure(self):
        for kind in ('plot', 'export'):
            for mode in ('no_status', 'old_status', 'inner_failed', 'wrong_files'):
                with self.subTest(kind=kind, mode=mode):
                    self.assert_failed(kind, FakeCOM(mode))

    def test_missing_or_corrupt_png_is_failure(self):
        for kind in ('plot', 'export'):
            for mode in ('missing_png', 'bad_png'):
                with self.subTest(kind=kind, mode=mode):
                    self.assert_failed(kind, FakeCOM(mode))

    def test_missing_or_empty_saved_project_is_failure(self):
        for mode in ('missing_project', 'empty_project'):
            with self.subTest(mode=mode):
                self.assert_failed('plot', FakeCOM(mode))

    def test_empty_export_is_failure(self):
        self.assert_failed('export', FakeCOM('empty_export'))

    def test_old_outputs_never_satisfy_missing_current_files(self):
        old = self.out / "plot's.png"
        png(old)
        content = old.read_bytes()
        (self.out / '_origin_tmp' / 'previous').mkdir(parents=True)
        (self.out / '_origin_tmp' / 'previous' / 'inner_status.json').write_text('{"status":"completed"}')
        self.assert_failed('plot', FakeCOM('missing_png'))
        self.assertEqual(old.read_bytes(), content)

    def test_success_has_manifest_and_no_failed_runs_removed(self):
        self.assert_failed('plot', FakeCOM('no_status'))
        failures = set((self.out / '_origin_tmp').iterdir())
        code, output = self.invoke('plot', FakeCOM())
        self.assertEqual(code, 0, output)
        manifest = json.loads((self.out / 'origin_plot_result.json').read_text())
        self.assertEqual({i['file'] for i in manifest['artifacts']}, {"plot's.png", "plot's.opju"})
        self.assertEqual(set((self.out / '_origin_tmp').iterdir()), failures)

    def test_no_opju_does_not_call_save(self):
        app = FakeCOM(fail='Save')
        self.assertEqual(self.invoke('plot', app, '--no-opju')[0], 0)
        self.assertNotIn('Save', app.calls)

    def test_partial_publication_invalidates_previous_completed_manifest(self):
        self.assertEqual(self.invoke('plot', FakeCOM())[0], 0)
        original = _run_artifacts.os.replace
        def replace(source, target):
            if Path(target) == self.out.resolve() / "plot's.opju":
                raise PermissionError('synthetic publication failure')
            return original(source, target)
        with patch.object(_run_artifacts.os, 'replace', replace):
            code, output = self.invoke('plot', FakeCOM())
        self.assertEqual(code, 1)
        self.assertNotIn('本次产物:', output)
        status = json.loads((self.out / 'origin_plot_result.json').read_text())
        self.assertEqual(status['status'], 'publishing')
        self.assertTrue((self.out / '_origin_tmp' / status['run_id'] / 'host_status.json').exists())

    def test_export_success_counts_only_this_run(self):
        (self.out / 'png').mkdir()
        png(self.out / 'png' / 'old.png')
        app = FakeCOM()
        code, output = self.invoke('export', app)
        self.assertEqual(code, 0, output)
        self.assertIn('CSV 1 个，PNG 1 个', output)
        manifest = json.loads((self.out / 'origin_export_result.json').read_text())
        self.assertNotIn('png/old.png', [i['file'] for i in manifest['artifacts']])
        self.assertNotEqual(app.loaded, self.source)
        self.assertFalse(app.loaded.exists())

    def test_render_escapes_quotes_backslashes_and_newlines(self):
        run = RunArtifacts(self.out)
        value = "C:\\test\\O'Brien\\@@STATUS@@\\plot\nname"
        path = run.render(SCRIPTS / '_inner_plot.py', SPEC=value)
        self.assertEqual(constants(path)['SPEC_PATH'], value)

    def test_inner_plot_exception_emits_failed_status(self):
        run = RunArtifacts(self.out)
        spec = run.root / 'spec.json'
        spec.write_text('{"style":{},"out_dir":"unused"}', encoding='utf-8')
        path = run.render(SCRIPTS / '_inner_plot.py', SPEC=str(spec))
        with patch.dict(sys.modules, {'originpro': SimpleNamespace()}):
            exec(compile(path.read_text(encoding='utf-8'), str(path), 'exec'), {})
        status = json.loads(run.status_path.read_text())
        self.assertEqual(status['status'], 'failed')
        self.assertIn('Traceback', '\n'.join(status['log']))

    def test_inner_export_table_read_error_emits_failed_status(self):
        run = RunArtifacts(self.out)
        path = run.render(SCRIPTS / '_inner_export.py', OUT=str(run.artifacts), DATASETS=False)
        class Book:
            name, lname = 'Book1', 'Book1'
            def __iter__(self):
                raise RuntimeError('synthetic cannot enumerate sheets')
        fake = SimpleNamespace(lt_exec=lambda cmd: True, get_lt_str=lambda key: 'Book1|',
                               find_book=lambda kind, name: Book())
        with patch.dict(sys.modules, {'originpro': fake}):
            exec(compile(path.read_text(encoding='utf-8'), str(path), 'exec'), {})
        status = json.loads(run.status_path.read_text())
        self.assertEqual(status['status'], 'failed')


if __name__ == '__main__':
    unittest.main()
