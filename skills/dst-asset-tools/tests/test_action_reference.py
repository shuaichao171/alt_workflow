"""只读查帧回归。使用合成动画、可选外部 Build 和重复图层。"""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'code'))
from anim_bin import Anim, AnimBin, AnimFrame, Element
from build_bin import Build, Frame, Symbol
from klei_hash import klei_hash as h

TOOL = ROOT / 'tools' / 'action_reference.py'


def packed_build(name, symbol, overlap=False):
    data = Build()
    data.name = name
    sym = Symbol(symbol)
    sym.frames = [Frame(4, 3, 3, -1, 40, 20)]
    if overlap:
        sym.frames.append(Frame(6, 1, 0, 0, 40, 20))
    data.symbols.append(sym)
    data.hash_table = {h(symbol): symbol}
    return data.to_bytes()


class ActionReferenceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.pack = Path(temp.name) / 'action.zip'
        self.hero = Path(temp.name) / 'build.zip'
        data = AnimBin()
        data.hash_table = {h(x): x for x in ['base', 'touch', 'arm', 'overlay']}
        data.hash_table[h('unknown')] = 'wrong'
        for name, mask in [('pose_up', 2), ('pose', 8), ('pose', 5)]:
            clip = Anim(name, mask, h('base'), 24)
            frame = AnimFrame()
            frame.elements = [
                Element(h('hand'), 6, h('arm'), -1, 2, 3, 4, 11, 12, -5),
                Element(h('prop'), 4, h('arm'), z=1),
                Element(h('hand'), 7, h('arm'), z=1),
                Element(h('unknown'), 0, h('overlay'), z=3)]
            final = AnimFrame()
            final.events = [h('touch'), h('touch')]
            clip.frames = [frame, final]
            data.anims.append(clip)
        self.anim = data.to_bytes()
        self.write(self.pack, {'dir/anim.bin': self.anim, 'build.bin': packed_build('props', 'prop')})
        self.write(self.hero, {'build.bin': packed_build('player', 'hand')})

    def write(self, path, files):
        with zipfile.ZipFile(path, 'w') as archive:
            for key, content in files.items():
                archive.writestr(key, content)

    def cli(self, *args, ok=True):
        inputs = [self.pack, self.hero]
        before = [p.read_bytes() for p in inputs]
        result = subprocess.run([sys.executable, str(TOOL), str(self.pack), *args],
                                capture_output=True, timeout=15)
        self.assertEqual([p.read_bytes() for p in inputs], before)
        if ok:
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, b'')
        self.assertNotIn(b'Traceback', result.stderr)
        return result.stderr

    def test_variants_events_layers_and_anchors(self):
        report = self.cli('--anim', 'pose', '--build-zip', str(self.hero),
                          '--frame', '1', '--frame', '0', '--frame', '0')
        self.assertEqual(report['builds'], {'embedded': 'props', 'external': 'player'})
        self.assertEqual([(a['index'], a['facing']) for a in report['variants']], [(1, 8), (2, 5)])
        for a in report['variants']:
            self.assertEqual((a['bank'], a['fps'], a['frame_count']), ('base', 24, 2))
            self.assertEqual([(e['frame'], e['event']) for e in a['events']], [(1, 'touch')] * 2)
            self.assertEqual([p['frame'] for p in a['poses']], [0, 1])
            rows = a['poses'][0]['elements']
            self.assertEqual([e['index'] for e in rows], [3, 1, 2, 0])
            self.assertEqual([e['occurrence'] for e in rows], [0, 0, 1, 2])
            self.assertEqual(rows[0]['symbol'], f'0x{h("unknown"):08x}')
            self.assertEqual(list(rows[1]['matches']), ['embedded'])
            self.assertEqual(rows[2]['matches'], {})
            self.assertEqual(rows[3]['symbol'], 'hand')
            self.assertEqual(rows[3]['matrix'], [[-1, 3, 11], [2, 4, 12]])
            self.assertEqual(rows[3]['matches']['external']['pivot_px'], [17, 11])
        self.assertEqual({(x['symbol_frame'], x['reason']) for x in report['unresolved']},
                         {(7, 'frame_gap'), (0, 'missing_symbol')})

    def test_anim_only_and_summary(self):
        self.write(self.pack, {'anim.bin': self.anim})
        data = self.cli('--anim', 'pose_up')
        self.assertIsNone(data['unresolved'])
        self.assertEqual(len(data['variants']), 1)
        self.assertEqual(data['variants'][0]['poses'], [])
        data = self.cli('--anim', 'pose', '--frame', '1', '--build-zip', str(self.hero))
        self.assertEqual(data['builds'], {'external': 'player'})
        self.assertTrue(any(x['symbol'] == 'hand' for x in data['unresolved']))

    def test_invalid_selection_or_ambiguous_build(self):
        for opts in [('--anim', 'missing'), ('--anim', 'pose', '--frame', '-1'),
                     ('--anim', 'pose', '--frame', '2')]:
            with self.subTest(opts=opts):
                self.cli(*opts, ok=False)
        self.write(self.hero, {'build.bin': packed_build('player', 'hand', overlap=True)})
        self.assertIn(b'overlapping', self.cli('--anim', 'pose', '--build-zip', str(self.hero), ok=False))

    def test_rejects_wrong_packages(self):
        self.write(self.hero, {'anim.bin': self.anim})
        self.assertIn(b'No build.bin', self.cli('--anim', 'pose', '--build-zip', str(self.hero), ok=False))
        self.write(self.pack, {'one/anim.bin': self.anim, 'two/ANIM.BIN': self.anim})
        self.assertIn(b'Multiple anim.bin', self.cli('--anim', 'pose', ok=False))
        self.write(self.pack, {'x': b'empty'})
        self.assertIn(b'No anim.bin', self.cli('--anim', 'pose', ok=False))
        self.pack.write_bytes(b'not a ZIP')
        self.cli('--anim', 'pose', ok=False)


if __name__ == '__main__':
    unittest.main()
