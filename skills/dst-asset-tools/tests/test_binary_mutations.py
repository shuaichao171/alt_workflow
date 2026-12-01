"""固定种子变异回归：输入可成功无损读取，或以 ValueError 拒绝。"""
import random
import unittest

from test_anim_bin import fixture as anim_fixture
from test_build_bin import fixture as build_fixture
from anim_bin import AnimBin
from build_bin import Build


class BinaryMutationTests(unittest.TestCase):
    def check_inputs(self, reader, seed, original):
        rng = random.Random(seed)
        for index in range(3000):
            if index % 2:
                data = bytearray(original)
                for _ in range(rng.randrange(1, 5)):
                    data[rng.randrange(len(data))] = rng.randrange(256)
                data = bytes(data)
            else:
                data = rng.randbytes(rng.randrange(len(original) + 32))
            with self.subTest(index=index):
                try:
                    parsed = reader.parse(data)
                except ValueError:
                    continue
                self.assertEqual(parsed.to_bytes(), data)

    def test_anim_mutations(self):
        self.check_inputs(AnimBin, 20261130, anim_fixture([(789, 'sprite')]))

    def test_build_mutations(self):
        self.check_inputs(Build, 20261201, build_fixture([(789, 'sprite')]))


if __name__ == '__main__':
    unittest.main()
