"""FSB 区域与音频包截断回归，仅构造字节，不播放或解码音频。"""
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'code'))
import fsb


def chunk(kind, payload, more=False, size=None):
    length = len(payload) if size is None else size
    return struct.pack('<I', (kind << 25) | (length << 1) | more) + payload


def bank(payload=b'\x01\x02', *, fmt=1, version=1, offsets=(0,), samples=2,
         chunks=b'', names=None):
    header = bytearray(60 if version == 1 else 64)
    header[:4] = b'FSB5'
    streams = b''.join(struct.pack('<Q', (samples << 34) | ((offset // 32) << 7) |
                                   (8 << 1) | bool(chunks)) + chunks for offset in offsets)
    names = b'' if names is None else names
    struct.pack_into('<6I', header, 4, version, len(offsets), len(streams),
                     len(names), len(payload), fmt)
    return bytes(header) + streams + names + payload


def change_u32(data, offset, value):
    modified = bytearray(data)
    struct.pack_into('<I', modified, offset, value)
    return bytes(modified)


def mpeg_frame():
    # MPEG1 Layer3, 32 kbps / 44100 Hz: 104 bytes; no MPEG2 length assumptions.
    return b'\xff\xfb\x10\x00' + bytes(100)


class FsbValidationTests(unittest.TestCase):
    def test_valid_versions_padding_names_and_pcm(self):
        names = struct.pack('<2I', 8, 14) + b'first\0second\0'
        for version in (0, 1):
            data = bank(bytes(range(34)), offsets=(0, 32), names=names, version=version) + b'trail'
            parsed = fsb.FsbBank.parse(data)
            self.assertEqual(parsed.trailing, 5)
            self.assertEqual([s.name for s in parsed.streams], ['first', 'second'])
            self.assertEqual([s.size for s in parsed.streams], [32, 2])
            self.assertEqual(parsed.to_wav(parsed.streams[0], data)[44:], bytes(range(32)))

    def test_empty_bank_and_zero_sample_stream(self):
        parsed = fsb.FsbBank.parse(bank(b'', offsets=()))
        self.assertEqual(parsed.streams, [])
        for fmt in (1, 11, 15):
            data = bank(b'', samples=0, fmt=fmt)
            parsed = fsb.FsbBank.parse(data)
            stream = parsed.streams[0]
            self.assertEqual(stream.read_data(data), b'')
            if fmt == 1:
                self.assertEqual(len(parsed.to_wav(stream, data)), 44)
            elif fmt == 11:
                self.assertEqual(parsed.to_mp3(stream, data), b'')
            else:
                self.assertEqual(stream.vorbis_packets(data), [])

    def test_every_truncated_prefix_is_rejected_as_value_error(self):
        for version in (0, 1):
            data = bank(names=struct.pack('<I', 4) + b'name\0', version=version)
            for length in range(len(data)):
                with self.subTest(version=version, length=length):
                    with self.assertRaises(ValueError):
                        fsb.FsbBank.parse(data[:length])

    def test_region_counts_and_offsets_cannot_escape(self):
        original = bank(bytes(64), offsets=(0, 32))
        invalid = [change_u32(original, 8, 1000000), change_u32(original, 12, 8),
                   change_u32(original, 16, 1000), change_u32(original, 20, 1000),
                   bank(bytes(64), offsets=(32, 0)), bank(b'\0', offsets=(32,))]
        for data in invalid:
            with self.subTest(data=data[:28]):
                with self.assertRaises(ValueError):
                    fsb.FsbBank.parse(data)

    def test_chunk_headers_payloads_and_known_minimum_sizes(self):
        invalid = [b'\0', chunk(4, b'x', size=20), chunk(4, b'', more=True)]
        invalid += [chunk(kind, bytes(size - 1))
                    for kind, size in ((1, 1), (2, 4), (3, 8), (11, 4), (14, 4))]
        for chunks in invalid:
            with self.subTest(chunks=chunks):
                with self.assertRaises(ValueError):
                    fsb.FsbBank.parse(bank(chunks=chunks))
        chunks = chunk(4, b'comment', True) + chunk(2, struct.pack('<I', 48000))
        self.assertEqual(fsb.FsbBank.parse(bank(chunks=chunks)).streams[0].sample_rate, 48000)

    def test_name_table_offsets_terminators_and_utf8(self):
        invalid = [b'\0', struct.pack('<I', 0) + b'name\0',
                   struct.pack('<I', 100) + b'name\0', struct.pack('<I', 4) + b'name',
                   struct.pack('<I', 4) + b'\xff\0']
        for names in invalid:
            with self.subTest(names=names):
                with self.assertRaises(ValueError):
                    fsb.FsbBank.parse(bank(names=names))
        with self.assertRaises(ValueError):
            fsb.FsbBank.parse(bank(bytes(64), offsets=(0, 32),
                                  names=struct.pack('<2I', 10, 8) + b'a\0b\0'))

    def test_read_data_rechecks_changed_input(self):
        data = bank()
        parsed = fsb.FsbBank.parse(data)
        with self.assertRaises(ValueError):
            parsed.streams[0].read_data(data[:-1])
        parsed.streams[0].size = -1
        with self.assertRaises(ValueError):
            parsed.streams[0].read_data(data)

    def test_pcm_declared_samples_require_complete_bytes(self):
        for fmt, depth in ((1, 1), (2, 2), (3, 3), (4, 4), (5, 4)):
            with self.subTest(fmt=fmt):
                data = bank(bytes(depth * 2 - 1), fmt=fmt)
                parsed = fsb.FsbBank.parse(data)
                with self.assertRaises(ValueError):
                    parsed.to_wav(parsed.streams[0], data)

    def test_vorbis_packet_boundaries_and_terminators(self):
        for tail in (b'', b'\0\0', b'\xff\xff', b'\0\0' + bytes(10)):
            data = bank(b'\x03\0abc' + tail, fmt=15)
            parsed = fsb.FsbBank.parse(data)
            self.assertEqual(parsed.streams[0].vorbis_packets(data), [b'abc'])
        for payload in (b'\x03', b'\x03\0ab', b'\x03\0abc\x01', b'\x03\0abc\0', b''):
            with self.subTest(payload=payload):
                data = bank(payload, fmt=15, chunks=chunk(11, struct.pack('<I', 1)))
                parsed = fsb.FsbBank.parse(data)
                with self.assertRaises(ValueError):
                    parsed.streams[0].vorbis_packets(data)
                with patch.object(fsb, 'vorbis_setup_table', return_value={1: b'\x05vorbis'}):
                    with self.assertRaises(ValueError):
                        parsed.to_ogg(parsed.streams[0], data)

    def test_vorbis_single_zero_alignment_padding_between_streams(self):
        frame = struct.pack('<H', 29) + b'a' * 29
        data = bank(frame + b'\0' + b'\x03\0xyz', fmt=15, offsets=(0, 32))
        parsed = fsb.FsbBank.parse(data)
        self.assertEqual(parsed.streams[0].vorbis_packets(data), [b'a' * 29])
        self.assertEqual(parsed.streams[1].vorbis_packets(data), [b'xyz'])
        for tail in (b'\x01', b'\xff'):
            malformed = bank(frame + tail, fmt=15)
            parsed = fsb.FsbBank.parse(malformed)
            with self.assertRaises(ValueError):
                parsed.streams[0].vorbis_packets(malformed)

    def test_complete_vorbis_packets_repackage_without_codec_execution(self):
        data = bank(b'\x03\0abc\x02\0de\xff\xff', fmt=15,
                    chunks=chunk(11, struct.pack('<I', 1)))
        parsed = fsb.FsbBank.parse(data)
        with patch.object(fsb, 'vorbis_setup_table', return_value={1: b'\x05vorbis'}):
            ogg = parsed.to_ogg(parsed.streams[0], data)
        # Synthetic framing only: dummy setup/audio bytes do not claim playable audio.
        self.assertEqual(ogg[:4], b'OggS')
        self.assertEqual(ogg.count(b'OggS'), 5)
        self.assertTrue(ogg.endswith(b'de'))

    def test_mpeg_frames_padding_and_truncation(self):
        frame = mpeg_frame()
        data = bank(frame + bytes(4) + frame + bytes(2), fmt=11)
        parsed = fsb.FsbBank.parse(data)
        self.assertEqual(parsed.to_mp3(parsed.streams[0], data), frame * 2)
        for payload in (frame[:-1], frame + b'\xff\xfb', frame + b'bad',
                        b'\xff\xfb\xf0\0', bytes(3)):
            with self.subTest(length=len(payload)):
                data = bank(payload, fmt=11)
                parsed = fsb.FsbBank.parse(data)
                with self.assertRaises(ValueError):
                    parsed.to_mp3(parsed.streams[0], data)

    def test_cli_rejects_bad_later_stream_before_any_output(self):
        # First PCM16 stream fits 2 samples; second has only 2 bytes instead of 4.
        self.assert_cli_rejected(bank(bytes(34), offsets=(0, 32), fmt=2))

    def test_cli_rejects_truncation_before_directory_and_listing(self):
        data = change_u32(bank(), 20, 100)
        self.assert_cli_rejected(data)
        self.assert_cli_rejected(data, listing=True)

    def test_cli_rejects_audio_packets_and_unsupported_format(self):
        crc = next(iter(fsb.vorbis_setup_table()))
        self.assert_cli_rejected(bank(b'\x04\0abc', fmt=15,
                                      chunks=chunk(11, struct.pack('<I', crc))))
        self.assert_cli_rejected(bank(mpeg_frame()[:-1], fmt=11))
        self.assert_cli_rejected(bank(fmt=17))

    def assert_cli_rejected(self, data, listing=False):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            src, out = root / 'bad.fsb', root / 'out'
            src.write_bytes(data)
            result = subprocess.run([sys.executable, '-B', str(ROOT / 'tools/fsb_extract.py'),
                                     str(src), str(out), *(['--list'] if listing else [])],
                                    capture_output=True, timeout=10)
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn(b'Traceback', result.stderr)
            self.assertFalse(out.exists())


if __name__ == '__main__':
    unittest.main()
