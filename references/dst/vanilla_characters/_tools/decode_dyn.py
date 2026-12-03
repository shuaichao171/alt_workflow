"""Decode installed DST default-character DYN archives for local art reference.

Transform adapted from UNOWEN-OwO/dyn_decrypt (MIT); see
decode_dyn_sources.txt and decode_dyn_LICENSE.txt beside this module.
No third-party dependencies. Source files are never modified.
"""

from __future__ import annotations

import argparse
import io
from pathlib import Path
import zipfile


_CHUNK_SIZE = 8
_INDICES = (5, 3, 6, 7, 4, 2, 0, 1)
_MAX_ARCHIVE_BYTES = 256 * 1024 * 1024


def decode_dyn(data: bytes) -> bytes:
    """Return ZIP bytes from a standard or shuffled/XOR DYN archive.

    ZIP input passes through unchanged. The original converter deliberately
    preserves the final 1--8 bytes, including a complete final eight-byte block.
    This validates ZIP structure; callers may additionally use ZipFile.testzip()
    to verify decompression and member CRCs.
    """
    if not isinstance(data, bytes):
        raise TypeError("data must be bytes")
    if not data or len(data) > _MAX_ARCHIVE_BYTES:
        raise ValueError("DYN archive must contain 1 byte to 256 MiB")

    if data.startswith(b"PK"):
        decoded = data
    else:
        decoded_buffer = bytearray(data)
        transform_end = ((len(data) - 1) // _CHUNK_SIZE) * _CHUNK_SIZE
        for target, source in enumerate(_INDICES):
            key = 0x8D + target
            decoded_buffer[target:transform_end:_CHUNK_SIZE] = bytes(
                value ^ key
                for value in data[source:transform_end:_CHUNK_SIZE]
            )
        decoded = bytes(decoded_buffer)

    if not decoded.startswith(b"PK") or not zipfile.is_zipfile(io.BytesIO(decoded)):
        raise ValueError("Input is not a supported DST DYN/ZIP archive")
    return decoded


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="Installed default-character .dyn")
    parser.add_argument("output", type=Path, help="New .zip output; never overwritten")
    args = parser.parse_args()

    if args.input.stat().st_size > _MAX_ARCHIVE_BYTES:
        parser.error("Input exceeds the 256 MiB archive limit")
    decoded = decode_dyn(args.input.read_bytes())
    with zipfile.ZipFile(io.BytesIO(decoded)) as archive:
        bad_member = archive.testzip()
        if bad_member is not None:
            raise ValueError(f"ZIP CRC failure: {bad_member}")
        names = archive.namelist()
    with args.output.open("xb") as output:
        output.write(decoded)
    print(f"Validated {len(names)} ZIP member(s): {', '.join(names)}")


if __name__ == "__main__":
    main()
