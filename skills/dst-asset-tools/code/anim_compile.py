"""SCML + PNG -> ANIM v4 / BILD v6 / KTEX 动画 ZIP。

移植 dst-lan anim2/pack.ts/build.ts 的流水线（MIT-0）；图像编码复用本项目
KTEX/squish，既有 ShelfPacker 不改。算法等价，不承诺 DXT 或归档字节相同。
"""
from dataclasses import dataclass
import hashlib
import io
import os
from pathlib import Path
import struct
import tempfile
import zipfile

try:
    from .anim_bin import AnimBin
    from .build_bin import Build, Symbol, Frame
    from .ktex import KTex
    from .pngio import read_png
    from .scml import parse_scml, sample_animations, MAX_XML
    from .scml_atlas import image_regions, pack_atlas
except ImportError:
    from anim_bin import AnimBin
    from build_bin import Build, Symbol, Frame
    from ktex import KTex
    from pngio import read_png
    from scml import parse_scml, sample_animations, MAX_XML
    from scml_atlas import image_regions, pack_atlas

MAX_PIXELS = 32 * 1024 * 1024
MAX_TOTAL_PIXELS = 128 * 1024 * 1024
MAX_IMAGES = 100000
MAX_VERTICES = 4000000
MAX_OUTPUT = 512 * 1024 * 1024


@dataclass
class Compiled:
    files: dict
    build_name: str
    pages: int
    symbols: int
    frames: int
    anims: int
    warnings: list


def _image_path(root, filename, build_name):
    relative = filename.replace('\\', '/').replace('%(prefab)s', build_name)
    if (not relative or relative.startswith('/') or ':' in relative or '\x00' in relative
            or '..' in relative.split('/')):
        raise ValueError('Unsafe SCML image path')
    target = (root / relative).resolve()
    if not target.is_relative_to(root):
        raise ValueError('SCML image path escapes project (including symlinks)')
    return target


def _trim(rects):
    if not rects:
        return None
    x, y = min(r[0] for r in rects), min(r[1] for r in rects)
    return x, y, max(r[0] + r[2] for r in rects) - x, max(r[1] + r[3] for r in rects) - y


def compile_scml(scml_path, *, size_limit=2048, pad=4, texture_format='dxt5', mips=True,
                 build_name=None):
    """编译到内存，不改输入。texture_format 可选 dxt5/rgba；默认完整 mip 链。"""
    if texture_format not in ('dxt5', 'rgba'):
        raise ValueError('texture_format must be dxt5 or rgba')
    source = Path(scml_path).resolve()
    if build_name is None:
        build_name = source.stem
    if (not isinstance(build_name, str) or not build_name.strip()
            or any(ord(c) < 32 or c in '<>:"/\\|?*' for c in build_name)
            or len(build_name.encode('utf-8')) > 1024):
        raise ValueError('Build name must be a non-empty name without path separators or control characters')
    with source.open('rb') as stream:
        data = stream.read(MAX_XML + 1)
    doc = parse_scml(data)
    root = source.parent
    pack_atlas([], size_limit, pad)  # 即使全透明工程也校验选项。
    images, cache, pixels = {}, {}, 0
    for folder in doc.folders.values():
        for file in sorted(folder.files.values(), key=lambda file: file.id):
            # --build changes the binary name, not the project's image locations.
            target = _image_path(root, file.name, source.stem)
            if target not in cache:
                width, height, rgba = read_png(target, max_pixels=MAX_PIXELS)
                pixels += width * height
                if pixels > MAX_TOTAL_PIXELS:
                    raise ValueError('Source image pixel budget exceeded')
                cache[target] = (width, height, rgba, image_regions(rgba, width, height))
            if len(images) >= MAX_IMAGES:
                raise ValueError('Source image count budget exceeded')
            images[folder.id, file.id] = cache[target]
    items = [(key, trim[2], trim[3]) for key, image in images.items()
             if (trim := _trim(image[3])) is not None]
    pages = pack_atlas(items, size_limit, pad)
    if sum(page.width * page.height for page in pages) > MAX_TOTAL_PIXELS:
        raise ValueError('Atlas total pixel budget exceeded')
    placements = {key: (page, value) for page in pages for key, value in page.placements.items()}
    build, corners = Build(), {}
    build.name, build.materials, build.hashtab_present = build_name, [p.name for p in pages], True
    for folder in sorted(doc.folders.values(), key=lambda folder: folder.hash):
        symbol, previous = Symbol(name=folder.name, namehash=folder.hash), None
        build.hash_table[folder.hash] = folder.name
        for file in sorted(folder.files.values(), key=lambda file: file.id):
            key = folder.id, file.id
            width, height, rgba, rects = images[key]
            x, y = width / 2 - file.pivot_x * width, file.pivot_y * height - height / 2
            points, quads = [], []
            if key in placements:
                page, (ax, ay, _, _) = placements[key]
                tx, ty, _, _ = _trim(rects)
                for rx, ry, rw, rh in rects:
                    x0, y0 = rx - file.pivot_x * width, ry - (1 - file.pivot_y) * height
                    x1, y1 = x0 + rw, y0 + rh
                    u0, u1 = (ax + rx - tx) / page.width, (ax + rx - tx + rw) / page.width
                    v0, v1 = 1 - (ay + ry - ty + rh) / page.height, 1 - (ay + ry - ty) / page.height
                    points.extend(((x0, y0), (x1, y0), (x0, y1), (x1, y1)))
                    for px, py, u, v in ((x0, y0, u0, v1), (x1, y0, u1, v1), (x0, y1, u0, v0),
                                         (x1, y0, u1, v1), (x1, y1, u1, v0), (x0, y1, u0, v0)):
                        try:
                            quads.append(struct.pack('<6f', px, py, 0, u, v, page.index))
                        except (OverflowError, struct.error) as error:
                            raise ValueError('Build vertex cannot be represented in BIN') from error
            corners[key] = points
            digest = hashlib.sha256(rgba).digest(), width, height, x, y
            if (previous == digest and symbol.frames
                    and file.id == symbol.frames[-1].num + symbol.frames[-1].duration):
                symbol.frames[-1].duration += 1
                continue
            previous = digest
            if len(build.alphaverts) + len(quads) > MAX_VERTICES:
                raise ValueError('Build vertex budget exceeded')
            symbol.frames.append(Frame(file.id, 1, x, y, width, height, len(build.alphaverts), len(quads)))
            build.alphaverts.extend(quads)
        build.symbols.append(symbol)
    animation = sample_animations(doc, corners)
    try:
        anim_bytes, build_bytes = animation.to_bytes(), build.to_bytes()
    except (OverflowError, struct.error) as error:
        raise ValueError('Compiled values cannot be represented in BIN') from error
    # 序列化后再解析，拒绝溢出到 f32 的 NaN/Inf 等不可载入输出。
    AnimBin.parse(anim_bytes)
    Build.parse(build_bytes)
    files = {'anim.bin': anim_bytes, 'build.bin': build_bytes}
    total_bytes = sum(map(len, files.values()))
    for page in pages:
        canvas = bytearray(page.width * page.height * 4)
        for key, (ax, ay, width, height) in page.placements.items():
            iw, ih, rgba, rects = images[key]
            tx, ty, _, _ = _trim(rects)
            for row in range(height):
                src, dst = ((ty + row) * iw + tx) * 4, ((ay + row) * page.width + ax) * 4
                canvas[dst:dst + width * 4] = rgba[src:src + width * 4]
        # from_rgba 自己处理整页翻转及预乘；不重复执行。
        payload = KTex.from_rgba(canvas, page.width, page.height,
                                fmt=2 if texture_format == 'dxt5' else 4,
                                mips=mips, premultiplied=texture_format == 'dxt5').to_bytes()
        total_bytes += len(payload)
        if total_bytes > MAX_OUTPUT:
            raise ValueError('Compiled output budget exceeded')
        files[page.name] = payload
    if total_bytes > MAX_OUTPUT:
        raise ValueError('Compiled output budget exceeded')
    return Compiled(files, build_name, len(pages), len(build.symbols),
                    sum(len(s.frames) for s in build.symbols), len(animation.anims), [])


def _zip_bytes(files):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
        for name, payload in files.items():
            entry = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            entry.compress_type = zipfile.ZIP_DEFLATED
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, payload)
    return stream.getvalue()


def compile_scml_to_zip(scml_path, zip_path, **options):
    """仅发布新 ZIP，暂存完成后用硬链接排他发布；不会覆盖已有路径。"""
    dest = Path(os.path.abspath(zip_path))
    if os.path.lexists(dest):
        raise ValueError('Output already exists; choose a new ZIP path')
    if dest.suffix.lower() != '.zip':
        raise ValueError('Output must have .zip extension')
    result = compile_scml(scml_path, **options)
    payload = _zip_bytes(result.files)
    if len(payload) > MAX_OUTPUT:
        raise ValueError('ZIP output budget exceeded')
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix='.anim-compile-', suffix='.tmp', dir=dest.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        # 同卷 hardlink 只在目标不存在时成功；没有检查/覆盖间的竞态窗口。
        # 不支持 hardlink 的文件系统明确失败，不回退到会覆盖文件的 rename。
        os.link(name, dest)
    finally:
        os.unlink(name)
    return result
