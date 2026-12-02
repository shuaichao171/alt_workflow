"""PNG 读写（纯 zlib，支持 8-bit RGB/RGBA/灰度/灰度alpha/索引，无隔行）。

- write_png(path, w, h, rgba)  rgba 为 bytes/bytearray，行主序 RGBA
- read_png(path) -> (w, h, rgba)
- encode_png_bytes / decode_png_bytes：兼容本地旧内存接口，复用同一校验实现
"""
import struct
import zlib


def encode_png(w, h, rgba):
    """RGBA -> PNG bytes，供内存转换链路复用；与 write_png 使用同一编码器。"""
    if (not isinstance(w, int) or not isinstance(h, int) or w < 1 or h < 1
            or w > 0x7fffffff or h > 0x7fffffff or len(rgba) != w * h * 4):
        raise ValueError('invalid PNG dimensions or rgba length')
    raw = bytearray()
    stride = w * 4
    for y in range(h):
        raw.append(0)  # filter: None
        raw += rgba[y * stride:(y + 1) * stride]
    cid = struct.pack('>IIBBBBB', w, h, 8, 6, 0, 0, 0)

    def chunk(tag, body):
        c = struct.pack('>I', len(body)) + tag + body
        return c + struct.pack('>I', zlib.crc32(tag + body) & 0xFFFFFFFF)

    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', cid)
            + chunk(b'IDAT', zlib.compress(bytes(raw), 9)) + chunk(b'IEND', b''))


def write_png(path, w, h, rgba):
    payload = encode_png(w, h, rgba)
    with open(path, 'wb') as stream:
        stream.write(payload)


def _paeth(a, b, c):
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    return b if pb <= pc else c


def read_png(path, *, max_pixels=32 * 1024 * 1024):
    """有界、校验 CRC 的 PNG 解码；不支持的位深/隔行明确拒绝。"""
    with open(path, 'rb') as stream:
        data = stream.read(128 * 1024 * 1024 + 1)
    if len(data) > 128 * 1024 * 1024:
        raise ValueError('PNG input budget exceeded')
    return decode_png(data, max_pixels=max_pixels)


def encode_png_bytes(w, h, rgba):
    return encode_png(w, h, rgba)


def decode_png_bytes(data, *, max_pixels=32 * 1024 * 1024):
    return decode_png(data, max_pixels=max_pixels)


def decode_png(data, *, max_pixels=32 * 1024 * 1024):
    if data[:8] != b'\x89PNG\r\n\x1a\n':
        raise ValueError('not a PNG')
    pos, width, height, ctype = 8, 0, 0, None
    idat, palette, transparency = bytearray(), None, None
    seen, idat_closed, ended = set(), False, False
    while pos < len(data):
        if len(data) - pos < 12:
            raise ValueError('Truncated PNG chunk')
        size, tag = struct.unpack_from('>I4s', data, pos)
        if size > len(data) - pos - 12:
            raise ValueError('Truncated PNG payload')
        body = data[pos + 8:pos + 8 + size]
        crc = struct.unpack_from('>I', data, pos + 8 + size)[0]
        if zlib.crc32(tag + body) & 0xffffffff != crc:
            raise ValueError('PNG CRC mismatch')
        pos += size + 12
        if not seen and tag != b'IHDR':
            raise ValueError('PNG IHDR must be first')
        if tag in (b'IHDR', b'PLTE', b'tRNS', b'IEND') and tag in seen:
            raise ValueError('Duplicate PNG chunk')
        if tag != b'IDAT' and b'IDAT' in seen:
            idat_closed = True
        if tag == b'IHDR':
            if size != 13:
                raise ValueError('Invalid PNG header')
            width, height, depth, ctype, compression, filtering, interlace = struct.unpack('>IIBBBBB', body)
            if not width or not height or width * height > max_pixels:
                raise ValueError('PNG pixel budget exceeded')
            if depth != 8 or ctype not in (0, 2, 3, 4, 6) or compression or filtering or interlace:
                raise ValueError('Unsupported PNG (need 8-bit noninterlaced)')
        elif tag == b'PLTE':
            if b'IDAT' in seen or not size or size > 768 or size % 3 or ctype in (0, 4):
                raise ValueError('Invalid PNG palette')
            palette = body
        elif tag == b'tRNS':
            if b'IDAT' in seen or ctype in (4, 6):
                raise ValueError('Invalid PNG transparency')
            if (ctype == 0 and size != 2 or ctype == 2 and size != 6
                    or ctype == 3 and (palette is None or not 1 <= size <= len(palette) // 3)):
                raise ValueError('Invalid PNG transparency')
            transparency = body
        elif tag == b'IDAT':
            if idat_closed or ctype == 3 and palette is None:
                raise ValueError('Invalid PNG IDAT order')
            idat += body
        elif tag == b'IEND':
            if size or b'IDAT' not in seen or pos != len(data):
                raise ValueError('Invalid PNG end')
            ended = True
            break
        elif not tag[0] & 32:
            raise ValueError('Unsupported critical PNG chunk')
        seen.add(tag)
    if not ended:
        raise ValueError('Missing PNG end')
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[ctype]
    stride = width * channels
    expected = (stride + 1) * height
    decoder = zlib.decompressobj()
    try:
        raw = decoder.decompress(idat, expected + 1)
    except zlib.error as error:
        raise ValueError('Invalid PNG zlib data') from error
    if len(raw) != expected or not decoder.eof or decoder.unused_data or decoder.unconsumed_tail:
        raise ValueError('Invalid PNG decompressed size')
    out, prev = bytearray(width * height * 4), bytearray(stride)
    transparent = struct.unpack('>' + ('H' if ctype == 0 else 'HHH'), transparency) \
        if transparency is not None and ctype in (0, 2) else None
    for y in range(height):
        kind = raw[y * (stride + 1)]
        if kind > 4:
            raise ValueError('Invalid PNG row filter')
        line = bytearray(raw[y * (stride + 1) + 1:(y + 1) * (stride + 1)])
        for i in range(stride):
            a = line[i - channels] if i >= channels else 0
            b, c = prev[i], prev[i - channels] if i >= channels else 0
            predictor = (0, a, b, (a + b) // 2, _paeth(a, b, c))[kind]
            line[i] = (line[i] + predictor) & 255
        for x in range(width):
            i, o = x * channels, (y * width + x) * 4
            if ctype in (0, 4):
                out[o:o + 4] = bytes([line[i]] * 3 + [line[i + 1] if ctype == 4 else
                                                       0 if transparent == (line[i],) else 255])
            elif ctype == 2:
                rgb = line[i:i + 3]
                out[o:o + 4] = rgb + bytes([0 if transparent == tuple(rgb) else 255])
            elif ctype == 3:
                index = line[i]
                if index * 3 + 3 > len(palette):
                    raise ValueError('PNG palette index out of bounds')
                out[o:o + 4] = palette[index * 3:index * 3 + 3] + bytes([
                    transparency[index] if transparency is not None and index < len(transparency) else 255])
            else:
                out[o:o + 4] = line[i:i + 4]
        prev = line
    return width, height, bytes(out)
