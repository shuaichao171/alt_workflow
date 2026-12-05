"""Follow returns independently editable frames without changing either input."""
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


if __name__ == '__main__':
    unittest.main()
