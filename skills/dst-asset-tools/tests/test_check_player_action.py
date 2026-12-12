"""纯玩家动作验包。只用临时合成包，不需要已安装的游戏。"""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from check_player_action import check_action
from anim_bin import Anim, AnimBin, AnimFrame, Element
from klei_hash import klei_hash as h


def make_clip(mask, name='gesture', bank='wilson'):
    clip = Anim(name, mask, h(bank))
    for i in range(3):
        frame = AnimFrame()
        frame.elements = [Element(h('hand'), i, h('ARM_normal')),
                          Element(h('hand'), 4, h('ARM_carry')),
                          Element(h('swap_object'), 1, h('ARM_carry'))]
        clip.frames.append(frame)
    return clip


class PlayerActionCheckTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'test.zip'
        self.data = AnimBin()
        self.data.anims = [make_clip(n) for n in (5, 8, 2)]

    def write(self, *, extra=None, member='anim.bin'):
        payload = self.data.to_bytes()
        with zipfile.ZipFile(self.path, 'w') as archive:
            archive.writestr(member, payload)
            if extra:
                archive.writestr(extra, b'not a player animation')
        return payload

    def check(self, **changes):
        args = dict(name='gesture', facings=[2, 5, 8], frames=3,
                    layers=['ARM_normal', 'ARM_carry', 'arm_carry'],
                    symbols=['hand', 'HAND', 'swap_object'], no_events=True)
        args.update(changes)
        return check_action(self.path, **args)

    def test_cli_checks_name_masks_and_metadata_without_writing(self):
        self.data.anims.append(make_clip(255, 'gesture_loop'))
        payload = self.write()
        before = self.path.read_bytes()
        argv = [sys.executable, str(ROOT / 'tools' / 'check_player_action.py'), str(self.path),
                '--anim', 'gesture', '--facing', '0x02', '0x05', '8', '--frames', '3',
                '--layers', 'ARM_normal', 'ARM_carry', '--symbols', 'hand', 'hand', '--no-events']
        result = subprocess.run(argv, timeout=15, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(data['anim_sha256'], hashlib.sha256(payload).hexdigest())
        self.assertEqual(data['other_animations_unchecked'], ['gesture_loop'])
        self.assertEqual([v['facing'] for v in data['variants']], [5, 8, 2])
        for v in data['variants']:
            self.assertEqual((v['frames'], v['fps'], v['seconds'], v['elements'], v['events']),
                             (3, 30, .1, 9, 0))
        rejected = subprocess.run(argv + ['--bank', 'wrong'], timeout=15, capture_output=True)
        self.assertNotEqual(rejected.returncode, 0)
        self.assertIn(b'bank', rejected.stderr)
        self.assertEqual(rejected.stdout, b'')
        self.assertEqual(before, self.path.read_bytes())

    def test_rejects_art_sources_or_nested_packages(self):
        for member in ('build.bin', 'atlas-0.tex', 'images/head.png', 'animation.xml'):
            with self.subTest(member=member):
                self.write(extra=member)
                with self.assertRaisesRegex(ValueError, 'only anim.bin'):
                    self.check()
        self.write(member='draft/anim.bin')
        with self.assertRaisesRegex(ValueError, 'ZIP root'):
            self.check()

    def test_each_frame_is_checked_including_last_direction(self):
        frame = self.data.anims[-1].frames[-1]
        frame.elements.pop(1)
        self.write()
        with self.assertRaisesRegex(ValueError, 'facing=0x02 F2: layer.*needs >= 2'):
            self.check()
        with self.assertRaisesRegex(ValueError, 'F2: symbol.*needs >= 2'):
            self.check(layers=[])
        # 分段隐藏持物可省略相应的整段逐帧要求。
        self.check(layers=['arm_normal'], symbols=['hand'])
        frame.elements.clear()
        self.write()
        with self.assertRaisesRegex(ValueError, 'empty frame'):
            self.check(layers=[], symbols=[])

    def test_wrong_timing_bank_and_masks(self):
        self.write()
        for change in [dict(bank='wrong'), dict(name='gest'), dict(frames=4),
                       dict(facings=[5]), dict(facings=[5, 5, 8, 2]), dict(facings=[256])]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.check(**change)
        self.data.anims.append(make_clip(2))
        self.write()
        with self.assertRaisesRegex(ValueError, 'facing'):
            self.check()
        self.data.anims.pop()
        self.data.anims[1].frame_rate = 40
        self.write()
        with self.assertRaisesRegex(ValueError, '30 FPS'):
            self.check()

    def test_custom_bank_one_mask_and_events(self):
        clip = make_clip(255, bank='custom')
        clip.frames[1].events = [h('beat'), h('beat')]
        self.data.anims = [clip]
        self.write()
        with self.assertRaisesRegex(ValueError, 'F1: unexpected animation event'):
            self.check(bank='custom', facings=[255])
        report = self.check(bank='custom', facings=[255], no_events=False)
        self.assertEqual(report['variants'][0]['events'], 2)

    def test_broken_binary_and_crc(self):
        payload = self.write()
        raw = self.path.read_bytes()
        offset = raw.index(payload) + len(payload) - 1
        self.path.write_bytes(raw[:offset] + bytes([raw[offset] ^ 1]) + raw[offset + 1:])
        with self.assertRaises(zipfile.BadZipFile):
            self.check()
        with zipfile.ZipFile(self.path, 'w') as archive:
            archive.writestr('anim.bin', payload[:-1])
        with self.assertRaises(ValueError):
            self.check()


if __name__ == '__main__':
    unittest.main()
