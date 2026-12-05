"""Follow returns independently editable frames without changing either input."""
import itertools
import math
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'code'))
from anim_bin import Anim, AnimBin, AnimFrame, Element
from follow import follow_symbol


def packed(anim):
    binary = AnimBin()
    binary.anims = [anim]
    return binary.to_bytes()


class FollowCopyTests(unittest.TestCase):
    def setUp(self):
        self.target = Anim('target')
        for i in range(2):
            frame = AnimFrame(i, i + 1, 20, 30)
            frame.events = [101 + i]
            frame.elements = [Element(1, 0, 10, tx=10 + i, ty=20, z=2),
                              Element(2, 0, 10, tx=30, ty=40)]
            self.target.frames.append(frame)
        self.child = Anim('child')
        frame = AnimFrame()
        frame.elements = [Element(3, 0, 20, tx=2, ty=3, z=4)]
        self.child.frames = [frame]

    def run_follow(self, **kwargs):
        return follow_symbol(self.target, self.child, symbol='anchor',
                             symbol_names={1: 'anchor'}, **kwargs)

    def test_inputs_unchanged_and_repeated_calls_do_not_accumulate(self):
        target_before, child_before = packed(self.target), packed(self.child)
        first = self.run_follow(z_index_offset=5)
        second = self.run_follow(z_index_offset=5)
        self.assertEqual(packed(self.target), target_before)
        self.assertEqual(packed(self.child), child_before)
        self.assertEqual([len(f.elements) for f in first], [3, 3])
        self.assertEqual([len(f.elements) for f in second], [3, 3])
        self.assertEqual((first[0].elements[-1].tx, first[0].elements[-1].ty,
                          first[0].elements[-1].z), (12, 23, 7))

    def test_output_elements_events_and_frames_are_independent(self):
        output = self.run_follow()
        output[0].x = 99
        output[0].events.append(999)
        output[0].elements[0].tx = 999
        output[0].elements[-1].ty = 999
        output[0].elements.append(Element(4, 0, 0))
        self.assertEqual(self.target.frames[0].x, 0)
        self.assertEqual(self.target.frames[0].events, [101])
        self.assertEqual(self.target.frames[0].elements[0].tx, 10)
        self.assertEqual(self.child.frames[0].elements[0].ty, 3)
        self.assertEqual(output[1].elements[-1].ty, 23)
        self.assertEqual(len(self.target.frames[0].elements), 2)
        self.assertEqual(len(output[1].elements), 3)

    def test_same_animation_as_target_and_child_is_bounded(self):
        class GuardedElements(list):
            def __iter__(self):
                original_length = len(self)
                for index, item in enumerate(super().__iter__()):
                    if index >= original_length:
                        raise AssertionError('input elements grew while being iterated')
                    yield item
        frame = self.target.frames[0]
        frame.elements = GuardedElements(frame.elements)
        self.target.frames = [frame]
        before = packed(self.target)
        output = follow_symbol(self.target, self.target, symbol='anchor', symbol_names={1: 'anchor'})
        self.assertEqual(len(output[0].elements), 4)
        self.assertEqual(packed(self.target), before)

    def test_shared_source_frames_yield_independent_output_frames(self):
        self.target.frames = [self.target.frames[0]] * 2
        output = self.run_follow()
        output[0].events.append(999)
        output[0].elements[0].ty = 999
        self.assertEqual(output[1].events, [101])
        self.assertEqual(output[1].elements[0].ty, 20)
        self.assertEqual(self.target.frames[0].events, [101])

    def test_all_matches_and_resampling_preserve_sources(self):
        self.target.frames[0].elements[1].symbol_hash = 1
        before = packed(self.target), packed(self.child)
        for alignment in ('unaligned', 'relength_child', 'relength_target'):
            output = self.run_follow(all_matches=True, alignment=alignment)
            self.assertEqual([len(frame.elements) for frame in output], [4, 3])
            self.assertEqual((packed(self.target), packed(self.child)), before)

    def test_unmatched_frame_and_exception_do_not_change_input(self):
        self.target.frames[1].elements[0].symbol_hash = 999
        before = packed(self.target), packed(self.child)
        self.assertIsNone(self.run_follow()[1])
        self.assertEqual((packed(self.target), packed(self.child)), before)
        def fail_on_second(frame, index, element, element_index):
            if index == 1:
                raise ValueError('synthetic predicate failure')
            return True
        self.target.frames[1].elements[0].symbol_hash = 1
        before = packed(self.target), packed(self.child)
        with self.assertRaises(ValueError):
            self.run_follow(predicate=fail_on_second)
        self.assertEqual((packed(self.target), packed(self.child)), before)

    def test_mutable_extension_fields_are_not_shared(self):
        self.child.frames[0].elements = [SimpleNamespace(
            a=1, b=0, c=0, d=1, tx=0, ty=0, z=0, extra={'labels': ['original']})]
        self.target.frames[0].extra = {'labels': ['frame']}
        output = self.run_follow()
        output[0].extra['labels'].append('changed')
        output[0].elements[-1].extra['labels'].append('changed')
        self.assertEqual(self.target.frames[0].extra, {'labels': ['frame']})
        self.assertEqual(self.child.frames[0].elements[0].extra, {'labels': ['original']})
        self.assertEqual(output[1].elements[-1].extra, {'labels': ['original']})


class FollowTransformTests(unittest.TestCase):
    """列向量：先作用 child，再 local，最后选中的锚点 S、R 和世界 T。"""
    POINTS = ((0, 0), (1, 0), (0, 1), (-2, 3))

    def follow(self, anchors, child_matrix=(1, 0, 0, 1, 0, 0), **options):
        target, child = Anim('target'), Anim('child')
        target_frame, child_frame = AnimFrame(), AnimFrame()
        target_frame.elements = [Element(1, 0, 10, *matrix) for matrix in anchors]
        child_frame.elements = [Element(3, 0, 20, *child_matrix)]
        target.frames, child.frames = [target_frame], [child_frame]
        before = packed(target), packed(child)
        result = follow_symbol(target, child, symbol='anchor', symbol_names={1: 'anchor'}, **options)
        self.assertEqual((packed(target), packed(child)), before)
        return result[0].elements[len(anchors):]

    def assert_points(self, element, expected):
        # 不调用生产代码中的矩阵乘法/分解；用点坐标验证独立计算的期望。
        for (x, y), (ex, ey) in zip(self.POINTS, expected):
            with self.subTest(point=(x, y)):
                self.assertAlmostEqual(element.a * x + element.c * y + element.tx, ex, places=10)
                self.assertAlmostEqual(element.b * x + element.d * y + element.ty, ey, places=10)

    def test_rotation_only_keeps_anchor_world_translation(self):
        # R90 * S(2,3)，关闭缩放后仍应在世界位置(10,20)，而非旋转后(-20,10)。
        element, = self.follow([(0, 2, -3, 0, 10, 20)], inherit_scale=False)
        self.assert_points(element, [(10, 20), (10, 21), (9, 20), (7, 18)])

    def test_all_inheritance_switches_with_local_child_and_mirror(self):
        # child: (x-y+4, 2x+3y+5)
        # local: 先S(4,.5)，再R90，再T(-2,6)。锚点为R90*S(2,sy)，T(7,11)。
        for sy in (3, -3):
            for position_x, position_y, rotation, scale in itertools.product((False, True), repeat=4):
                with self.subTest(sy=sy, x=position_x, y=position_y, rotation=rotation, scale=scale):
                    element, = self.follow(
                        [(0, 2, -sy, 0, 7, 11)], (1, 2, -1, 3, 4, 5),
                        inherit_position_x=position_x, inherit_position_y=position_y,
                        inherit_rotation=rotation, inherit_scale=scale,
                        local_x=-2, local_y=6, local_scale_x=4, local_scale_y=.5,
                        local_rotation_degrees=90)
                    expected = []
                    for x, y in self.POINTS:
                        cx, cy = x - y + 4, 2 * x + 3 * y + 5
                        lx, ly = -.5 * cy - 2, 4 * cx + 6
                        sx, scaled_y = (2 * lx, sy * ly) if scale else (lx, ly)
                        rx, ry = (-scaled_y, sx) if rotation else (sx, scaled_y)
                        expected.append((rx + (7 if position_x else 0), ry + (11 if position_y else 0)))
                    self.assert_points(element, expected)

    def test_average_rotation_uses_circular_mean_and_each_world_position(self):
        # +170/-170 度的圆平均是180度；每个锚点保留自己的平移与有符号缩放。
        anchors = []
        for degrees, sx, sy, tx, ty in ((170, 2, 3, 10, 20), (-170, 4, -2, 40, -5)):
            angle = math.radians(degrees)
            anchors.append((sx * math.cos(angle), sx * math.sin(angle),
                            -sy * math.sin(angle), sy * math.cos(angle), tx, ty))
        first, second = self.follow(anchors, (1, 0, 0, 1, 1, 2), all_matches=True,
                                    average_rotation=True, local_x=3, local_y=4)
        self.assert_points(first, [(2 - 2 * x, 2 - 3 * y) for x, y in self.POINTS])
        self.assert_points(second, [(24 - 4 * x, 7 + 2 * y) for x, y in self.POINTS])

    def test_average_rotation_respects_rotation_and_position_switches(self):
        anchors = [(0, 2, -3, 0, 10, 20), (4, 0, 0, -2, 40, -5)]
        # 关闭rotation时，average_rotation不能改变缩放和世界Y平移。
        first, second = self.follow(anchors, all_matches=True, average_rotation=True,
                                    inherit_rotation=False, inherit_position_x=False)
        self.assert_points(first, [(2 * x, 3 * y + 20) for x, y in self.POINTS])
        self.assert_points(second, [(4 * x, -2 * y - 5) for x, y in self.POINTS])
        # 默认只选首个锚点，平均也只能包含首个锚点；局部原点仍在锚点世界位置。
        only, = self.follow(anchors, average_rotation=True, inherit_position_y=False)
        self.assert_points(only, [(10 - 3 * y, 2 * x) for x, y in self.POINTS])

    def test_default_full_inheritance_preserves_raw_shear_and_singular_matrix(self):
        # 全继承必须直接保留原矩阵，不能经过会丢失剪切/退化信息的R*S分解。
        for anchor in ((2, 1, 3, -4, 5, 6), (0, 0, 3, 4, 5, 6)):
            with self.subTest(anchor=anchor):
                element, = self.follow([anchor])
                self.assertEqual((element.a, element.b, element.c, element.d, element.tx, element.ty), anchor)


if __name__ == '__main__':
    unittest.main()
