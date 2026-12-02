"""可选的编译源实现对照与本地真实包往返，默认无需外部依赖。"""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
import zipfile

from test_anim_decompile import fixtures, package
from test_anim_compile import compare_anim
from anim_compile import compile_scml, compile_scml_to_zip
from anim_decompile import decompile_zip_to_directory, read_archive
from anim_bin import AnimBin
from build_bin import Build

SOURCE = os.environ.get('DST_LAN_REFERENCE')


@unittest.skipUnless(SOURCE, 'set DST_LAN_REFERENCE for source compiler comparison')
class CompileOracleTests(unittest.TestCase):
    def test_build_and_animation_match_source_compiler(self):
        build, anim, tex, _ = fixtures()
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            source = package(root / 'source.zip', build, anim, {'atlas-0.tex': tex})
            project = decompile_zip_to_directory(source, root / 'project')
            actual = compile_scml(project.scml_path, texture_format='rgba')
            output = root / 'node'
            output.mkdir()
            script = """
const path = require('path'), fs = require('fs');
const {packScml} = require(path.join(process.env.DST_LAN_REFERENCE, 'out/lib/anim2/pack'));
packScml(process.argv[1]).then(out => {
 for (const name of ['anim.bin', 'build.bin']) fs.writeFileSync(path.join(process.argv[2], name), out.files.get(name));
}).catch(e => { console.error(e); process.exitCode = 1; });
"""
            result = subprocess.run(['node', '-e', script, str(project.scml_path), str(output)],
                                    capture_output=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            compare_anim(self, (output / 'anim.bin').read_bytes(), actual.files['anim.bin'])
            # 图集布局/顶点/轴心/持续帧/名称表在相同样本上也应一致，不比较有损 tex 字节。
            self.assertEqual((output / 'build.bin').read_bytes(), actual.files['build.bin'])
            source_anim = AnimBin.parse((output / 'anim.bin').read_bytes())
            python_anim = AnimBin.parse(actual.files['anim.bin'])
            for a, b in zip(source_anim.anims[0].frames, python_anim.anims[0].frames):
                self.assertEqual((a.x, a.y, a.w, a.h), (b.x, b.y, b.w, b.h))


    def test_legacy_interpolation_matches_source(self):
        from test_scml import LEGACY
        from pngio import write_png
        # 源实现要求父骨骼先于子骨骼；Python 额外支持无序父引用，
        # 此处只比较双方共同支持的输入，不把已知行为差异混成回归。
        # 默认 pivot、默认 spin、spin=0 和循环边界已按 SCML 规范修正，
        # 这些语义由 test_scml 单独断言；源工具对照使用显式共同参数。
        import xml.etree.ElementTree as ET
        root_xml = ET.fromstring(LEGACY)
        root_xml.find('entity/animation').set('looping', 'false')
        for image in root_xml.findall('folder/file'):
            image.set('pivot_x', '0')
            image.set('pivot_y', '1')
        for key in root_xml.findall('.//timeline/key'):
            key.set('spin', '1')
        main = root_xml.find('entity/animation/mainline/key')
        first = main.find('bone_ref')
        main.remove(first)
        main.insert(1, first)
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            scml = root / 'legacy.scml'
            scml.write_bytes(ET.tostring(root_xml))
            write_png(root / 'sprite.png', 4, 4, bytes([80, 120, 160, 255] * 16))
            result = compile_scml(scml, texture_format='rgba')
            target = root / 'node-anim.bin'
            script = """
const path = require('path'), fs = require('fs');
const {packScml} = require(path.join(process.env.DST_LAN_REFERENCE, 'out/lib/anim2/pack'));
packScml(process.argv[1]).then(out => fs.writeFileSync(process.argv[2], out.files.get('anim.bin')))
.catch(e => { console.error(e); process.exitCode = 1; });
"""
            process = subprocess.run(['node', '-e', script, str(scml), str(target)],
                                     capture_output=True, timeout=30)
            self.assertEqual(process.returncode, 0, process.stderr)
            compare_anim(self, target.read_bytes(), result.files['anim.bin'])


@unittest.skipUnless(os.environ.get('DST_DECOMPILE_ZIP'), 'set DST_DECOMPILE_ZIP for real-asset compile roundtrip')
class RealCompileTests(unittest.TestCase):
    def test_real_asset_python_decompile_compile_roundtrip(self):
        source = os.environ['DST_DECOMPILE_ZIP']
        archive = read_archive(source)
        candidates = [p for p in archive if p.rsplit('/', 1)[-1].lower() == 'anim.bin']
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            project = decompile_zip_to_directory(source, root / 'project',
                                                  build_zip=os.environ.get('DST_DECOMPILE_BUILD'))
            output = root / 'result.zip'
            result = compile_scml_to_zip(project.scml_path, output, texture_format='rgba')
            if candidates:
                compare_anim(self, archive[candidates[0]], result.files['anim.bin'])
            build = Build.parse(result.files['build.bin'])
            with zipfile.ZipFile(output) as packed:
                self.assertEqual(set(packed.namelist()), {'anim.bin', 'build.bin', *build.materials})
            # 本地真实输出也必须能由同一公开入口再次读取，不依赖手工修工程。
            back = decompile_zip_to_directory(output, root / 'back')
            self.assertEqual(back.animations, project.animations)
            self.assertEqual(back.images, project.images)


if __name__ == '__main__':
    unittest.main()
