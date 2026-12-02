"""统一 CLI 与两个转换入口共用实现，保留本地命令及命名选项。"""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile

from test_anim_decompile import fixtures, package
from test_anim_compile import compare_anim
from anim_decompile import decompile_zip_to_directory
from build_bin import Build
from klei_hash import klei_hash
from pngio import read_png

TOOL = Path(__file__).resolve().parents[1] / 'tools' / 'scml_convert.py'


class ConvertCliTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.build, self.anim, self.tex, _ = fixtures()
        self.source = package(self.root / 'source.zip', self.build, self.anim,
                              {'atlas-0.tex': self.tex})
        self.project = decompile_zip_to_directory(self.source, self.root / 'original')

    def cli(self, *args, success=True):
        result = subprocess.run([sys.executable, str(TOOL), *map(str, args)],
                                capture_output=True, encoding='utf-8', errors='replace',
                                timeout=30)
        if success:
            self.assertEqual(result.returncode, 0, result.stderr)
        else:
            self.assertNotEqual(result.returncode, 0, result.stdout)
        return result

    def test_roundtrip_preserves_matrices_hashes_events_and_pixels(self):
        project = self.root / 'cli-project'
        response = self.cli('zip2scml', self.source, project, '--json')
        scml = Path(json.loads(response.stdout)['scml_path'])
        result = self.root / 'compiled.zip'
        response = self.cli('scml2zip', scml, result, '--format', 'rgba', '--no-mips', '--json')
        self.assertEqual(json.loads(response.stdout)['animations'], 1)
        with zipfile.ZipFile(result) as archive:
            compare_anim(self, self.anim.to_bytes(), archive.read('anim.bin'))
        restored = self.root / 'restored'
        self.cli('zip2scml', result, restored)
        for source in project.rglob('*.png'):
            self.assertEqual(read_png(source), read_png(restored / source.relative_to(project)))

    def test_build_override_changes_build_name_and_keeps_animation(self):
        result = self.root / 'renamed.zip'
        response = self.cli('scml2zip', self.project.scml_path, result,
                            '--build', 'custom_build', '--format', 'rgba', '--json')
        self.assertEqual(json.loads(response.stdout)['build_name'], 'custom_build')
        with zipfile.ZipFile(result) as archive:
            self.assertEqual(Build.parse(archive.read('build.bin')).name, 'custom_build')
            compare_anim(self, self.anim.to_bytes(), archive.read('anim.bin'))

    def test_name_override_only_changes_scml_filename(self):
        target = self.root / 'named'
        response = self.cli('zip2scml', self.source, target, '--name', 'renamed', '--json')
        named = target / 'renamed.scml'
        self.assertEqual(Path(json.loads(response.stdout)['scml_path']), named)
        self.assertEqual(ET.tostring(ET.parse(named).getroot()),
                         ET.tostring(ET.parse(self.project.scml_path).getroot()))
        self.assertEqual([p.name for p in target.glob('*.scml')], ['renamed.scml'])
        for source in self.project.output_directory.rglob('*.png'):
            self.assertEqual(source.read_bytes(),
                             (target / source.relative_to(self.project.output_directory)).read_bytes())

    def test_existing_output_is_never_overwritten(self):
        target = self.root / 'existing.zip'
        target.write_bytes(b'keep existing archive')
        self.cli('scml2zip', self.project.scml_path, target, success=False)
        self.assertEqual(target.read_bytes(), b'keep existing archive')
        directory = self.root / 'existing'
        directory.mkdir()
        marker = directory / 'keep.txt'
        marker.write_bytes(b'keep existing project')
        self.cli('zip2scml', self.source, directory, success=False)
        self.assertEqual(list(directory.iterdir()), [marker])
        self.assertEqual(marker.read_bytes(), b'keep existing project')

    def test_unknown_missing_and_wrong_direction_options_fail(self):
        for options in (['--unknown'], ['--build'], ['--name', 'wrong'], ['--format', 'bad']):
            with self.subTest(options=options):
                target = self.root / 'invalid.zip'
                self.cli('scml2zip', self.project.scml_path, target, *options, success=False)
                self.assertFalse(target.exists())
        for options in (['--unknown'], ['--name'], ['--build', 'wrong']):
            with self.subTest(options=options):
                target = self.root / 'invalid-project'
                self.cli('zip2scml', self.source, target, *options, success=False)
                self.assertFalse(target.exists())
        self.cli('unknown-direction', self.source, self.root / 'absent', success=False)
        self.cli(success=False)

    def test_name_override_cannot_escape_output_directory(self):
        for name in ('../escape', 'nested/name', 'nested\\name'):
            with self.subTest(name=name):
                target = self.root / 'unsafe'
                self.cli('zip2scml', self.source, target, '--name', name, success=False)
                self.assertFalse(target.exists())
        self.assertFalse((self.root / 'escape.scml').exists())

    def test_invalid_empty_names_fail_without_creating_output(self):
        for name in ('', ' ', '../outside', 'bad\nname'):
            with self.subTest(build=name):
                target = self.root / 'bad-build.zip'
                self.cli('scml2zip', self.project.scml_path, target,
                         '--build', name, success=False)
                self.assertFalse(target.exists())
        for name in ('', ' ', '.', '..', 'CON', 'bad\nname'):
            with self.subTest(out_name=name):
                target = self.root / 'bad-name'
                self.cli('zip2scml', self.source, target, '--name', name, success=False)
                self.assertFalse(target.exists())

    def test_scml_name_cannot_collide_with_image_folder(self):
        # 新名称与素材目录大小写不同，也不能在 Windows 上合成文件/目录冲突。
        symbol_name = 'export.SCML'
        symbol_hash = klei_hash(symbol_name)
        self.build.symbols[0].namehash = symbol_hash
        self.build.hash_table = {symbol_hash: symbol_name}
        source = package(self.root / 'collision.zip', self.build,
                         textures={'atlas-0.tex': self.tex})
        target = self.root / 'collision'
        result = self.cli('zip2scml', source, target, '--name', 'export', success=False)
        self.assertIn('Output path collision', result.stderr)
        self.assertFalse(target.exists())
        self.assertFalse(list(self.root.glob('.anim-decompile-*')))


if __name__ == '__main__':
    unittest.main()
