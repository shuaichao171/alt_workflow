"""SCML 解析与插值测试，不依赖图像编码器。"""
import copy
import math
from pathlib import Path
import sys
import unittest
import xml.etree.ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'code'))
from scml import parse_scml, sample_animations, sample_track, base_layer_name
from klei_hash import klei_hash


LEGACY = '''<spriter_data>
<folder id="7" name="sprite"><file id="99" name="sprite.png"/></folder>
<entity id="0" name="bank"><animation id="0" name="walk_side" length="132">
<mainline><key id="0" time="0">
<bone_ref id="8" parent="9" timeline="1" key="0"/>
<bone_ref id="9" timeline="0" key="0"/>
<object_ref id="5" parent="8" timeline="2" key="10" z_index="0"/>
</key></mainline>
<timeline id="0" name="root" object_type="bone">
<key id="0" time="0" spin="1"><bone x="10" angle="350"/></key>
<key id="1" time="66"><bone x="30" angle="10"/></key>
</timeline>
<timeline id="1" name="child" object_type="bone"><key id="0"><bone x="4" y="2"/></key></timeline>
<timeline id="2" name="hand_4_35">
<key id="10" time="0" spin="0"><object folder="7" file="99" x="2"/></key>
<key id="20" time="66"><object folder="7" file="99" x="6"/></key>
</timeline></animation></entity></spriter_data>'''


def sample(data=LEGACY):
    doc = parse_scml(data)
    return doc, sample_animations(doc, {(7, 99): [(0, 0), (4, 4)]}).anims[0]


class ScmlTests(unittest.TestCase):
    def test_file_pivot_defaults_follow_scml_and_explicit_values_win(self):
        doc = parse_scml(LEGACY)
        file = doc.folders[7].files[99]
        self.assertEqual((file.pivot_x, file.pivot_y), (0, 1))
        root = ET.fromstring(LEGACY)
        root.find('folder/file').set('pivot_x', '.25')
        root.find('folder/file').set('pivot_y', '.75')
        file = parse_scml(ET.tostring(root)).folders[7].files[99]
        self.assertEqual((file.pivot_x, file.pivot_y), (.25, .75))

    def test_spin_defaults_positive_and_zero_holds_only_rotation(self):
        # BrashMonkey SCML reference: spin defaults to +1; spin=0 returns angleA.
        for spin, expected in ((None, 180), ('0', 10), ('1', 180), ('-1', 0)):
            root = ET.fromstring(LEGACY)
            keys = root.findall('.//timeline[@id="0"]/key')
            keys[0].attrib.pop('spin', None)
            if spin is not None:
                keys[0].set('spin', spin)
            keys[0].find('bone').set('angle', '10')
            keys[1].find('bone').set('angle', '350')
            animation = parse_scml(ET.tostring(root)).animations[0]
            obj = sample_track(animation.timelines[0], 33, animation.length)
            with self.subTest(spin=spin):
                self.assertAlmostEqual(obj.angle, expected)
                self.assertAlmostEqual(obj.x, 20)  # spin=0 still interpolates position.

    def test_legacy_loop_tail_wraps_without_extrapolating(self):
        root = ET.fromstring(LEGACY)
        root.find('entity/animation').set('length', '100')
        doc, anim = sample(ET.tostring(root))
        self.assertEqual(doc.animations[0].times, [0, 33, 66, 99, 132])
        # The extra legacy frame at 132ms evaluates at 32ms in this 100ms loop.
        source = doc.animations[0]
        for timeline in source.timelines.values():
            a = sample_track(timeline, 132, 100)
            b = sample_track(timeline, 32, 100)
            self.assertEqual(a, b)
        # Compare the complete hierarchy against a frame baked at t=32.
        doc.animations[0].times = [32]
        frame = sample_animations(doc, {(7, 99): [(0, 0), (4, 4)]}).anims[0].frames[0]
        a, b = anim.frames[-1].elements[0], frame.elements[0]
        for attr in ('symbol_hash', 'frame', 'layer_hash', 'a', 'b', 'c', 'd', 'tx', 'ty', 'z'):
            self.assertEqual(getattr(a, attr), getattr(b, attr))

    def test_zero_length_loop_is_finite(self):
        root = ET.fromstring(LEGACY)
        root.find('entity/animation').set('length', '0')
        for timeline in root.findall('.//timeline'):
            for key in list(timeline)[1:]:
                timeline.remove(key)
        _, anim = sample(ET.tostring(root))
        self.assertEqual(len(anim.frames), 1)
        self.assertTrue(math.isfinite(anim.frames[0].elements[0].tx))

    def test_events_fire_once_on_sample_grid_without_mainline_keys(self):
        root = ET.fromstring(LEGACY)
        animation = root.find('entity/animation')
        events = ET.SubElement(animation, 'eventline', id='0', name='step')
        for i, time in enumerate((0, 33)):
            ET.SubElement(events, 'key', id=str(i), time=str(time))
        _, anim = sample(ET.tostring(root))
        event = klei_hash('step')
        self.assertEqual([frame.events for frame in anim.frames],
                         [[event], [event], [], [], []])

    def test_event_at_unsampled_mainline_key_is_rejected(self):
        root = ET.fromstring(LEGACY)
        animation = root.find('entity/animation')
        key = copy.deepcopy(animation.find('mainline/key'))
        key.set('id', '1')
        key.set('time', '13')
        animation.find('mainline').append(key)
        events = ET.SubElement(animation, 'eventline', id='0', name='step')
        ET.SubElement(events, 'key', time='13')
        with self.assertRaisesRegex(ValueError, 'Event time'):
            parse_scml(ET.tostring(root))

    def test_linear_interpolation_spin_bone_hierarchy_and_legacy_frames(self):
        doc, anim = sample()
        self.assertEqual((anim.name, anim.facing, len(anim.frames), anim.frame_rate), ('walk', 5, 5, 30))
        # t=33: root x=20 angle=360, child (4,-2), object x=4 => tx=28, ty=-2
        el = anim.frames[1].elements[0]
        self.assertAlmostEqual(el.tx, 28)
        self.assertAlmostEqual(el.ty, -2)
        self.assertAlmostEqual(el.a, 1)
        self.assertAlmostEqual(el.b, 0)
        self.assertEqual(el.layer_hash, klei_hash('hand'))
        self.assertEqual(el.frame, 99)
        self.assertEqual(base_layer_name('healingarrow_a'), 'healingarrow_a')
        self.assertEqual(base_layer_name('tail-4_35'), 'tail')

    def test_step_interpolation(self):
        root = ET.fromstring(LEGACY)
        for key in root.findall('.//timeline/key'):
            key.set('curve_type', 'instant')
        _, anim = sample(ET.tostring(root))
        a, b = anim.frames[0].elements[0], anim.frames[1].elements[0]
        self.assertEqual((a.tx, a.ty, a.a, a.b), (b.tx, b.ty, b.a, b.b))

    def test_nonlooping_last_key_holds_while_looping_wraps(self):
        root = ET.fromstring(LEGACY)
        root.find('entity/animation').set('looping', 'false')
        _, anim = sample(ET.tostring(root))
        a, b = anim.frames[2].elements[0], anim.frames[-1].elements[0]
        self.assertEqual((a.tx, a.ty, a.a, a.b), (b.tx, b.ty, b.a, b.b))
        _, looped = sample()
        self.assertNotEqual(looped.frames[-1].elements[0].tx, a.tx)

    def test_negative_spin(self):
        root = ET.fromstring(LEGACY)
        keys = root.findall('.//timeline[@id="0"]/key')
        keys[0].set('spin', '-1')
        keys[0].find('bone').set('angle', '10')
        keys[1].find('bone').set('angle', '350')
        _, anim = sample(ET.tostring(root))
        self.assertAlmostEqual(anim.frames[1].elements[0].a, 1)
        self.assertAlmostEqual(anim.frames[1].elements[0].b, 0)

    def test_invalid_references_duplicates_and_cycles(self):
        changes = [lambda r: r.find('.//object_ref').set('timeline', '999'),
                   lambda r: r.find('.//object_ref').set('key', '999'),
                   lambda r: r.find('.//object_ref').set('parent', '999'),
                   lambda r: r.find('.//bone_ref[@id="9"]').set('parent', '8'),
                   lambda r: r.find('.//object').set('folder', '999'),
                   lambda r: r.find('.//object').set('file', '999'),
                   lambda r: r.find('.//timeline[@id="1"]').set('id', '0'),
                   lambda r: r.find('.//timeline[@id="2"]/key').set('curve_type', 'bezier'),
                   lambda r: r.find('.//object').set('a', '.5'),
                   lambda r: r.find('.//object').set('pivot_x', '.2'),
                   lambda r: r.find('.//bone').set('x', 'nan'),
                   lambda r: r.find('.//file').set('id', '-1')]
        for change in changes:
            root = ET.fromstring(LEGACY)
            change(root)
            with self.subTest(change=change), self.assertRaises(ValueError):
                parse_scml(ET.tostring(root))

    def test_mainline_and_event_validation(self):
        root = ET.fromstring(LEGACY)
        animation = root.find('entity/animation')
        events = ET.SubElement(animation, 'eventline', id='0', name='step')
        ET.SubElement(events, 'key', time='0')
        _, anim = sample(ET.tostring(root))
        self.assertEqual(anim.frames[0].events, [klei_hash('step')])
        events.find('key').set('time', '13')
        with self.assertRaisesRegex(ValueError, 'Event time'):
            parse_scml(ET.tostring(root))

    def test_unknown_children_do_not_silently_disappear(self):
        root = ET.fromstring(LEGACY)
        ET.SubElement(root.find('entity/animation'), 'soundline')
        with self.assertRaisesRegex(ValueError, 'Unsupported SCML element'):
            parse_scml(ET.tostring(root))

    def test_xml_and_invalid_numeric_guards(self):
        for data in ('<broken>', '<wrong/>', '<!DOCTYPE x [<!ENTITY x "a">]><spriter_data/>',
                     LEGACY.replace('length="132"', 'length="1e100"'),
                     LEGACY.replace('length="132"', 'length="nan"')):
            with self.subTest(data=data[:30]), self.assertRaises(ValueError):
                parse_scml(data)

    def test_duplicate_bank_name_facing_rejected(self):
        root = ET.fromstring(LEGACY)
        entity = root.find('entity')
        animation = copy.deepcopy(entity.find('animation'))
        animation.set('id', '1')
        entity.append(animation)
        with self.assertRaisesRegex(ValueError, 'variant'):
            parse_scml(ET.tostring(root))

    def test_explicit_hash_keeps_literal_layer_name(self):
        root = ET.fromstring(LEGACY)
        node = root.find('.//timeline[@id="2"]')
        node.set('dst_hash', str(klei_hash('hand_4_35')))
        doc, anim = sample(ET.tostring(root))
        self.assertEqual(doc.names[klei_hash('hand_4_35')], 'hand_4_35')
        self.assertEqual(anim.frames[0].elements[0].layer_hash, klei_hash('hand_4_35'))


if __name__ == '__main__':
    unittest.main()
