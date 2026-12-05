"""MPEG1/2 Layer III frame boundaries from fixed, synthetic headers and lengths."""
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'code'))
import fsb


def frame(version, bitrate_index, rate_index, length, padding=0, protection=1, channel_mode=0):
    return bytes([0xff, 0xe0 | version << 3 | 1 << 1 | protection,
                  bitrate_index << 4 | rate_index << 2 | padding << 1,
                  channel_mode << 6]) + bytes((i * 17) % 251 for i in range(length - 4))


def bank(payload):
    header = bytearray(60)
    header[:4] = b'FSB5'
    struct.pack_into('<6I', header, 4, 1, 1, 8, 0, len(payload), 11)
    return bytes(header) + struct.pack('<Q', (1152 << 34) | (5 << 1)) + payload


def extract(payload):
    data = bank(payload)
    parsed = fsb.FsbBank.parse(data)
    return parsed.to_mp3(parsed.streams[0], data)


class MpegFrameTests(unittest.TestCase):
    def test_original_mpeg2_64kbps_22050_two_frames(self):
        audio = frame(2, 8, 0, 208)
        self.assertEqual(extract(audio * 2), audio * 2)

    def test_all_bitrate_indices_at_base_rates(self):
        # Fixed expected sizes from FFmpeg 7 bitrate table / header equations.
        # https://ffmpeg.org/doxygen/7.0/mpegaudiotabs_8h.html
        # https://www.ffmpeg.org/doxygen/7.0/mpegaudiodecheader_8c_source.html#l00091
        lengths = {
            3: (104, 130, 156, 182, 208, 261, 313, 365, 417, 522, 626, 731, 835, 1044),
            2: (26, 52, 78, 104, 130, 156, 182, 208, 261, 313, 365, 417, 470, 522),
        }
        for version, sizes in lengths.items():
            for index, length in enumerate(sizes, 1):
                for padding in (0, 1):
                    with self.subTest(version=version, index=index, padding=padding):
                        audio = frame(version, index, 0, length + padding, padding)
                        self.assertEqual(extract(audio + bytes(3) + audio + bytes(2)), audio * 2)

    def test_other_rates_crc_flag_and_channel_modes(self):
        # Index 8: MPEG1=112kbps, MPEG2=64kbps; all six supported rates covered.
        for version, rate, length in ((3, 1, 336), (3, 2, 504),
                                      (2, 1, 192), (2, 2, 288)):
            for padding, protection, channel in ((0, 0, 0), (1, 1, 3)):
                with self.subTest(version=version, rate=rate, padding=padding):
                    audio = frame(version, 8, rate, length + padding, padding, protection, channel)
                    self.assertEqual(extract(audio), audio)

    def test_variable_bitrate_frames_keep_order(self):
        for version, first_size, second_size in ((3, 104, 365), (2, 26, 208)):
            audio = frame(version, 1, 0, first_size) + frame(version, 8, 0, second_size)
            self.assertEqual(extract(audio), audio)

    def test_unsupported_headers_are_explicit_errors(self):
        valid = frame(2, 8, 0, 208)
        invalid = [frame(0, 8, 0, 208), frame(1, 8, 0, 208),
                   frame(2, 0, 0, 208), frame(2, 15, 0, 208), frame(2, 8, 3, 208)]
        for layer in (0, 2, 3):
            value = bytearray(valid)
            value[1] = (value[1] & ~6) | layer << 1
            invalid.append(bytes(value))
        for value in invalid:
            with self.subTest(header=value[:4]):
                with self.assertRaises(ValueError):
                    extract(value)

    def test_truncated_frame_and_invalid_tail_still_rejected(self):
        for version, length in ((3, 365), (2, 208)):
            audio = frame(version, 8, 0, length)
            for cut in (1, 2, 3, 4, length - 1):
                with self.subTest(version=version, cut=cut):
                    with self.assertRaises(ValueError):
                        extract(audio[:cut])
            for bad_tail in (b'\xff', b'bad'):
                with self.assertRaises(ValueError):
                    extract(audio + bad_tail)

    def test_cli_mpeg2_bytes_and_bad_input_no_output(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, output = root / 'bank.fsb', root / 'out'
            audio = frame(2, 8, 0, 208)
            source.write_bytes(bank(audio + bytes(4) + audio))
            args = [sys.executable, '-B', str(ROOT / 'tools/fsb_extract.py'), str(source), str(output)]
            result = subprocess.run(args, capture_output=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual((output / '000_stream.mp3').read_bytes(), audio * 2)
            for payload in (audio[:-1], frame(0, 8, 0, 208)):
                source.write_bytes(bank(payload))
                bad_output = root / 'bad-out'
                result = subprocess.run(args[:-1] + [str(bad_output)], capture_output=True, timeout=10)
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn(b'Traceback', result.stderr)
                self.assertFalse(bad_output.exists())


if __name__ == '__main__':
    unittest.main()
