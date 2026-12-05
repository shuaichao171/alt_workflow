"""BC3 alpha encoder checked against the palette reconstructed from written bytes."""
from pathlib import Path
import random
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'code'))
import dxt


def decode_alpha_oracle(block):
    # Microsoft BC3 equations; independently read the encoded endpoints and selectors.
    # https://learn.microsoft.com/en-us/windows/win32/direct3d10/d3d10-graphics-programming-guide-resources-block-compression#bc3
    a, b = block[:2]
    if a > b:
        palette = [a, b] + [(a * (7 - step) + b * step) // 7 for step in range(1, 7)]
    else:
        palette = [a, b] + [(a * (5 - step) + b * step) // 5 for step in range(1, 5)] + [0, 255]
    packed = int.from_bytes(block[2:8], 'little')
    return palette, [palette[(packed >> (3 * index)) & 7] for index in range(16)]


class Bc3AlphaEncoderTests(unittest.TestCase):
    def assert_nearest_written_palette(self, samples):
        encoded = dxt.encode_bc3_alpha(samples)
        self.assertEqual(len(encoded), 8)
        palette, decoded = decode_alpha_oracle(encoded)
        for original, actual in zip(samples, decoded):
            self.assertEqual(abs(original - actual), min(abs(original - value) for value in palette))
        return encoded, decoded

    def test_original_interpolated_alpha_regression(self):
        samples = [0, 255] + [36] * 14
        encoded, decoded = self.assert_nearest_written_palette(samples)
        self.assertGreater(encoded[0], encoded[1])
        self.assertEqual(decoded, samples)

    def test_constant_alpha_all_byte_values_exact(self):
        for alpha in range(256):
            with self.subTest(alpha=alpha):
                _, decoded = self.assert_nearest_written_palette([alpha] * 16)
                self.assertEqual(decoded, [alpha] * 16)

    def test_all_alpha_values_and_deterministic_blocks_choose_valid_selectors(self):
        for alpha in range(256):
            with self.subTest(alpha=alpha):
                self.assert_nearest_written_palette([0, 255] + [alpha] * 14)
        rng = random.Random(1411)
        for _ in range(100):
            self.assert_nearest_written_palette([rng.randrange(256) for _ in range(16)])

    def test_bc23_entry_point_and_partial_blocks_preserve_alpha(self):
        alphas = [0, 255, 218, 182, 145, 109, 72, 36]
        for w, h in ((4, 4), (5, 3), (1, 1)):
            with self.subTest(w=w, h=h):
                pixels = bytes(channel for index in range(w * h)
                               for channel in (64, 96, 128, alphas[index % len(alphas)]))
                encoded = dxt.encode_bc23(pixels, w, h, 'bc3')
                # Independent oracle reconstructs alpha block coordinates, including clipped edges.
                expected = bytearray(w * h)
                offset = 0
                for by in range((h + 3) // 4):
                    for bx in range((w + 3) // 4):
                        _, decoded = decode_alpha_oracle(encoded[offset:offset + 8])
                        offset += 16
                        for py in range(4):
                            for px in range(4):
                                x, y = bx * 4 + px, by * 4 + py
                                if x < w and y < h:
                                    expected[y * w + x] = decoded[py * 4 + px]
                actual = dxt.decode_bc23(encoded, w, h, 'bc3')[3::4]
                self.assertEqual(actual, expected)
                # The full 4x4 palette fixture contains exactly representable values.
                if (w, h) == (4, 4):
                    self.assertEqual(actual, pixels[3::4])


if __name__ == '__main__':
    unittest.main()
