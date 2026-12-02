"""ZIP -> SCML + PNG：移植自 dst-lan anim2/decompile.ts（MIT-0）。

复用 ANIM/BILD/KTEX/PNG 模块，不调用外部程序。SCML 的辅助骨骼表达任意
二维仿射变换；dst_* 扩展记录原始名称、哈希、朝向、帧率、帧数和深度。
仅恢复二进制保存的信息，不声称还原原始工程的骨骼命名或插值曲线。
"""
from dataclasses import dataclass
import math
import os
from pathlib import Path
import posixpath
import re
import shutil
import stat
import struct
import tempfile
import zipfile
import xml.etree.ElementTree as ET

try:
    from .anim_bin import AnimBin
    from .build_bin import Build
    from .klei_hash import klei_hash
    from .ktex import KTex, FORMAT_BLOCK, FORMAT_UNCOMPRESSED
    from .pngio import encode_png
except ImportError:
    from anim_bin import AnimBin
    from build_bin import Build
    from klei_hash import klei_hash
    from ktex import KTex, FORMAT_BLOCK, FORMAT_UNCOMPRESSED
    from pngio import encode_png

MAX_ZIP = 256 * 1024 * 1024
MAX_EXPANDED = 512 * 1024 * 1024
MAX_PIXELS = 32 * 1024 * 1024
MAX_TOTAL_PIXELS = 128 * 1024 * 1024
MAX_FILES = 100000
MAX_KEYS = 1000000
MAX_OUTPUT = 512 * 1024 * 1024
FACING_SUFFIX = {255: '', 1: '_right', 2: '_up', 4: '_left', 8: '_down',
                 16: '_upright', 32: '_upleft', 64: '_downright', 128: '_downleft',
                 5: '_side', 48: '_upside', 192: '_downside', 15: '_90s', 240: '_45s'}


@dataclass
class Decompiled:
    files: dict
    build_name: str
    animations: int
    images: int
    warnings: list


@dataclass
class Published:
    build_name: str
    animations: int
    images: int
    warnings: list
    output_directory: Path
    scml_path: Path


def archive_path(value):
    """仅用于虚拟 ZIP 路径；永不直接解压不可信路径。"""
    value = value.replace('\\', '/')
    if (not value or value.startswith('/') or re.search(r'[:\x00-\x1f]', value)
            or '..' in value.split('/')):
        raise ValueError('Unsafe archive path')
    safe = '/'.join(part for part in value.split('/') if part not in ('', '.'))
    if not safe:
        raise ValueError('Empty archive path')
    return safe


def read_archive(path):
    files, seen, total = {}, set(), 0
    with open(path, 'rb') as stream:
        if os.fstat(stream.fileno()).st_size > MAX_ZIP:
            raise ValueError('ZIP exceeds input budget')
        with zipfile.ZipFile(stream) as archive:
            entries = archive.infolist()
            if len(entries) > 20000:
                raise ValueError('ZIP entry count exceeds budget')
            for entry in entries:
                name = archive_path(entry.orig_filename)
                key = name.casefold()
                if key in seen:
                    raise ValueError('Duplicate archive path')
                seen.add(key)
                if (entry.flag_bits & 1 or entry.compress_type not in (0, 8)
                        or stat.S_ISLNK(entry.external_attr >> 16)):
                    raise ValueError('Encrypted, linked or unsupported ZIP entry')
                total += entry.file_size
                if entry.file_size > MAX_ZIP or total > MAX_EXPANDED:
                    raise ValueError('ZIP expansion budget exceeded')
                if not entry.is_dir():
                    # ZipExtFile also checks CRC and the local header name.
                    with archive.open(entry) as member:
                        payload = member.read(entry.file_size + 1)
                    if len(payload) != entry.file_size:
                        raise ValueError('ZIP member size mismatch')
                    files[name] = payload
    return files


def _find(files, leaf):
    matches = [name for name in files if posixpath.basename(name).lower() == leaf]
    if len(matches) > 1:
        raise ValueError(f'Multiple {leaf} files; split the packages first')
    return matches[0] if matches else None


def disk_name(value):
    value = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', value).rstrip('. ')[:120]
    # 按 UTF-8 字节也限长，为目录内重复前缀和帧编号预留余量。
    value = value.encode('utf-8')[:120].decode('utf-8', 'ignore').rstrip('. ')
    if not value or re.match(r'^(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)', value, re.I):
        value = '_' + (value or 'unnamed')
    return value


def _number(value):
    if not math.isfinite(value):
        raise ValueError('Non-finite SCML value')
    return '0' if abs(value) < 1e-13 else repr(value)


def _round(value):
    # Python round 是 ties-to-even；源实现 JS Math.round 是 floor(x + .5)。
    return math.floor(value + .5)


def decompose_affine(matrix):
    """A = R(outer) diag(sx,sy) R(inner)，角度单位为度；支持反射/剪切/奇异矩阵。"""
    a, b, c, d = matrix[:4]
    phi = .5 * math.atan2(2 * (a * c + b * d), a * a + b * b - c * c - d * d)
    cp, sp = math.cos(phi), math.sin(phi)
    x, y = a * cp + c * sp, b * cp + d * sp
    sx = math.hypot(x, y)
    if sx < 1e-20:
        return 0., 0., 0., 0.
    return math.degrees(math.atan2(y, x)), -math.degrees(phi), sx, (a * d - b * c) / sx


def _name(hash_value, names, kind, warnings):
    value = names.get(hash_value)
    if value is not None and klei_hash(value) == hash_value:
        return value
    value = f'{kind}_hash_{hash_value}'
    warnings.append(f'Missing name for hash {hash_value}; using {value}; original hash retained in dst_hash.')
    return value


def _page(data, remaining_pixels):
    """先校验 mip 尺寸与负载，才调用共享解码器，防止巨大分配/截断读取。"""
    try:
        tex = KTex.parse(data)
    except struct.error as error:
        raise ValueError('Truncated KTEX header') from error
    # BC1 的旧解码路径另有待修复问题；不能在此静默产出错误透明像素。
    if tex.fmt not in (1, 2, 4, 5) or tex.tex_type != 1:
        raise ValueError('Unsupported atlas format/type (need 2D DXT3/DXT5/RGB/RGBA)')
    for w, h, stride, length, payload in tex.mips:
        if not w or not h or w * h > MAX_PIXELS:
            raise ValueError('Atlas pixel budget exceeded')
        if tex.fmt in FORMAT_UNCOMPRESSED:
            expected = w * h * FORMAT_UNCOMPRESSED[tex.fmt]
        else:
            bw, bh, size = FORMAT_BLOCK[tex.fmt]
            expected = ((w + bw - 1) // bw) * ((h + bh - 1) // bh) * size
        if length != expected or len(payload) != expected:
            raise ValueError('Invalid atlas mip payload size')
    width, height = tex.mips[0][:2]
    if width * height > remaining_pixels:
        raise ValueError('Atlas total pixel budget exceeded')
    raw = bytearray(tex.decode_mip(0))
    for offset in range(0, len(raw), 4):
        if raw[offset + 3] == 0:
            raw[offset:offset + 3] = bytes(3)
    return width, height, bytes(raw)


def _validate_build(build):
    vertices = [struct.unpack('<6f', raw) for raw in build.alphaverts]
    for vertex in vertices:
        page, u, v = vertex[5], vertex[3], vertex[4]
        if (not page.is_integer() or not 0 <= page < len(build.materials)
                or not -1e-5 <= u <= 1.00001 or not -1e-5 <= v <= 1.00001):
            raise ValueError('Invalid atlas vertex')
    for symbol in build.symbols:
        end = -1
        for frame in sorted(symbol.frames, key=lambda frame: frame.num):
            if (not frame.duration or frame.num + frame.duration > 0x100000000
                    or frame.w < 0 or frame.h < 0 or frame.av_count % 3):
                raise ValueError('Invalid build frame')
            if frame.num < end:
                raise ValueError('Overlapping build frame ranges')
            end = frame.num + frame.duration
            for index in range(frame.av_start, frame.av_start + frame.av_count, 3):
                if len({vertices[index + n][5] for n in range(3)}) != 1:
                    raise ValueError('Triangle spans different atlases')
    return vertices


def _raster(frame, vertices, pages, width, height):
    out = bytearray(width * height * 4)
    left, top = frame.x - frame.w / 2, frame.y - frame.h / 2
    for index in range(frame.av_start, frame.av_start + frame.av_count, 3):
        a, b, c = vertices[index:index + 3]
        pw, ph, rgba = pages[int(a[5])]
        ax, ay, bx, by, cx, cy = a[0] - left, a[1] - top, b[0] - left, b[1] - top, c[0] - left, c[1] - top
        det = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy)
        if abs(det) < 1e-12:
            continue
        for y in range(max(0, math.floor(min(ay, by, cy))), min(height, math.ceil(max(ay, by, cy)))):
            for x in range(max(0, math.floor(min(ax, bx, cx))), min(width, math.ceil(max(ax, bx, cx)))):
                px, py = x + .5, y + .5
                u = ((by - cy) * (px - cx) + (cx - bx) * (py - cy)) / det
                v = ((cy - ay) * (px - cx) + (ax - cx) * (py - cy)) / det
                w = 1 - u - v
                if min(u, v, w) < -1e-6:
                    continue
                tx = max(0, min(pw - 1, math.floor((u * a[3] + v * b[3] + w * c[3]) * pw)))
                ty = max(0, min(ph - 1, math.floor((1 - u * a[4] - v * b[4] - w * c[4]) * ph)))
                src, dst = (ty * pw + tx) * 4, (y * width + x) * 4
                out[dst:dst + 4] = rgba[src:src + 4]
    return out


def decompile_zip(input_zip, *, build_zip=None, missing_images='error', out_name=None):
    """返回内存工程；missing_images='placeholder' 才显式允许缺图透明占位。"""
    if missing_images not in ('error', 'placeholder'):
        raise ValueError('missing_images must be error or placeholder')
    if out_name is not None and (not isinstance(out_name, str) or disk_name(out_name) != out_name):
        raise ValueError('Output name must be a safe filename stem, without directories')
    archive = read_archive(input_zip)
    build_archive = read_archive(build_zip) if build_zip is not None else archive
    build_path, anim_path = _find(build_archive, 'build.bin'), _find(archive, 'anim.bin')
    if build_path is None:
        raise ValueError('No build.bin; supply a separate build ZIP for animation-only input')
    build = Build.parse(build_archive[build_path])
    anim = AnimBin.parse(archive[anim_path]) if anim_path else AnimBin()
    strings = [build.name, *build.materials, *build.hash_table.values(), *anim.hash_table.values(),
               *(a.name for a in anim.anims)]
    for value in strings:
        if len(value.encode('utf-8')) > 1024 * 1024 or any(
                ord(char) not in (9, 10, 13) and not (32 <= ord(char) <= 0xd7ff
                or 0xe000 <= ord(char) <= 0xfffd or 0x10000 <= ord(char) <= 0x10ffff)
                for char in value):
            raise ValueError('Invalid or oversized XML string')
    key_count = sum(1 + 2 * len(frame.elements) + len(frame.events)
                    for animation in anim.anims for frame in animation.frames)
    if key_count > MAX_KEYS:
        raise ValueError('SCML key count budget exceeded')
    for animation in anim.anims:
        duration = len(animation.frames) * (1000 / animation.frame_rate)
        if not math.isfinite(duration) or duration > 9007199254740991:
            raise ValueError('Animation duration exceeds safe timing range')
    if any(a.frame_rate > 1000 for a in anim.anims):
        raise ValueError('Invalid animation frame rate (maximum 1000)')
    vertices = _validate_build(build)
    names = {**anim.hash_table, **build.hash_table}
    warnings, pages, page_pixels = [], [], 0
    for material in build.materials:
        texture = archive_path(posixpath.join(posixpath.dirname(build_path), archive_path(material)))
        if texture not in build_archive:
            raise ValueError(f'Missing atlas {material}')
        page = _page(build_archive[texture], MAX_TOTAL_PIXELS - page_pixels)
        page_pixels += page[0] * page[1]
        if page_pixels > MAX_TOTAL_PIXELS:
            raise ValueError('Atlas total pixel budget exceeded')
        pages.append(page)
    root = ET.Element('spriter_data', scml_version='1.0', generator='dst-asset-tools', generator_version='1')
    files, refs, folder_nodes, folder_paths = {}, {}, {}, set()
    output_bytes = pixels = image_count = 0
    path_keys, directory_keys = set(), set()

    def add(name, payload):
        nonlocal output_bytes
        safe = archive_path(name)
        output_bytes += len(payload)
        if output_bytes > MAX_OUTPUT or len(files) >= MAX_FILES:
            raise ValueError('SCML output budget exceeded')
        key = safe.casefold()
        parents = {'/'.join(key.split('/')[:n]) for n in range(1, len(key.split('/')))}
        if key in path_keys or key in directory_keys or parents & path_keys:
            raise ValueError('Output path collision')
        path_keys.add(key)
        directory_keys.update(parents)
        files[safe] = payload

    def file_node(folder, index, name, width, height, px, py):
        ET.SubElement(folder, 'file', id=str(index), name=name, width=str(width), height=str(height),
                      pivot_x=_number(px), pivot_y=_number(py))

    for folder, symbol in enumerate(build.symbols):
        name = _name(symbol.namehash, names, 'symbol', warnings)
        disk = disk_name(name)
        if disk.casefold() in folder_paths:
            raise ValueError(f'Output folder collision: {disk}')
        folder_paths.add(disk.casefold())
        node = ET.SubElement(root, 'folder', id=str(folder), name=name, dst_hash=str(symbol.namehash))
        folder_nodes[symbol.namehash] = node
        for frame in sorted(symbol.frames, key=lambda frame: frame.num):
            width, height = max(1, _round(frame.w)), max(1, _round(frame.h))
            pixels += width * height
            if (width * height > MAX_PIXELS or pixels > MAX_TOTAL_PIXELS
                    or frame.duration > MAX_FILES or image_count + frame.duration > MAX_FILES):
                raise ValueError('Build image size/count budget exceeded')
            png = encode_png(width, height, _raster(frame, vertices, pages, width, height))
            px, py = (frame.w / 2 - frame.x) / width, 1 - (frame.h / 2 - frame.y) / height
            for held in range(frame.duration):
                index = frame.num + held
                filename = f'{disk}/{disk}-{index}.png'
                add(filename, png)
                refs[symbol.namehash, index] = (folder, index)
                image_count += 1
                file_node(node, index, filename, width, height, px, py)
    for animation in anim.anims:
        for frame in animation.frames:
            for element in frame.elements:
                key = element.symbol_hash, element.frame
                if key in refs:
                    continue
                if missing_images != 'placeholder':
                    raise ValueError(f'Animation {animation.name} needs unavailable symbol {element.symbol_hash}, frame {element.frame}; use a compatible build or explicitly enable placeholders')
                disk = f'_missing_{element.symbol_hash}'
                if disk.casefold() in folder_paths or image_count >= MAX_FILES:
                    raise ValueError('Missing-image output path/count conflict')
                node = folder_nodes.get(element.symbol_hash)
                if node is None:
                    node = ET.SubElement(root, 'folder', id=str(len(folder_nodes)),
                                         name=_name(element.symbol_hash, names, 'symbol', warnings),
                                         dst_hash=str(element.symbol_hash))
                    folder_nodes[element.symbol_hash] = node
                filename = f'{disk}/{element.frame}.png'
                add(filename, encode_png(1, 1, bytes(4)))
                file_node(node, element.frame, filename, 1, 1, 0, 1)
                refs[key] = (int(node.get('id')), element.frame)
                image_count += 1
                warnings.append(f'Transparent placeholder for unavailable symbol/frame {key[0]}:{key[1]}; no source image was invented.')
    _animations(root, anim, refs, names, warnings)
    if not root.findall('entity'):
        ET.SubElement(root, 'entity', id='0', name=build.name)
    build_name = disk_name(build.name or Path(input_zip).stem)
    ET.indent(root, space='\t')
    # 限流写 XML，避免大量重复名称在 tostring 时先构造超预算大字符串。
    chunks = []
    xml_size = 0

    class Sink:
        def write(self, payload):
            nonlocal xml_size
            xml_size += len(payload)
            if output_bytes + xml_size + 1 > MAX_OUTPUT:
                raise ValueError('SCML output budget exceeded')
            chunks.append(payload)

    ET.ElementTree(root).write(Sink(), encoding='utf-8', xml_declaration=True)
    payload = b''.join(chunks) + b'\n'
    add((out_name if out_name is not None else build_name) + '.scml', payload)
    return Decompiled(files, build_name, sum(bool(a.frames) for a in anim.anims), image_count,
                      list(dict.fromkeys(warnings)))


def _animations(root, source, refs, names, warnings):
    entities, animation_id, keys = {}, 0, 0
    for anim in source.anims:
        if not anim.frames:
            warnings.append(f'Skipped empty animation {anim.name}')
            continue
        suffix = FACING_SUFFIX.get(anim.facing)
        if suffix is None:
            warnings.append(f'Nonstandard facing {anim.facing} in {anim.name}; preserved in dst_facing.')
        if anim.root_hash not in entities:
            entities[anim.root_hash] = ET.SubElement(root, 'entity', id=str(anim.root_hash),
                name=_name(anim.root_hash, names, 'bank', warnings), dst_hash=str(anim.root_hash))
        interval = 1000 / anim.frame_rate
        animation = ET.SubElement(entities[anim.root_hash], 'animation', id=str(animation_id),
            name=anim.name + (suffix or ''), length=str(_round(len(anim.frames) * interval)),
            interval=_number(interval), looping='true', dst_name=anim.name, dst_facing=str(anim.facing),
            dst_fps=_number(anim.frame_rate), dst_frame_count=str(len(anim.frames)))
        animation_id += 1
        mainline = ET.SubElement(animation, 'mainline')
        tracks, events = {}, {}
        for frame_index, frame in enumerate(anim.frames):
            keys += 1 + len(frame.elements) * 2 + len(frame.events)
            if keys > MAX_KEYS:
                raise ValueError('SCML key count budget exceeded')
            time = str(_round(frame_index * interval))
            main = ET.SubElement(mainline, 'key', id=str(frame_index), time=time)
            occurrences = {}
            for z, element in enumerate(sorted(frame.elements, key=lambda e: -e.z)):
                occurrence = occurrences.get(element.layer_hash, 0)
                occurrences[element.layer_hash] = occurrence + 1
                slot = element.layer_hash, occurrence
                if slot not in tracks:
                    tracks[slot] = (len(tracks), [], [])
                track_id, bones, objects = tracks[slot]
                key = str(len(objects))
                ET.SubElement(main, 'bone_ref', id=str(track_id), timeline=str(track_id * 2), key=key)
                ET.SubElement(main, 'object_ref', id=str(track_id), parent=str(track_id),
                    timeline=str(track_id * 2 + 1), key=key, z_index=str(z), dst_z=_number(element.z))
                outer, inner, sx, sy = decompose_affine((element.a, element.b, element.c, element.d))
                bone = ET.Element('key', id=key, time=time, curve_type='instant', spin='0')
                ET.SubElement(bone, 'bone', x=_number(element.tx), y=_number(-element.ty),
                              angle=_number(-outer), scale_x=_number(sx), scale_y=_number(sy))
                bones.append(bone)
                obj = ET.Element('key', id=key, time=time, curve_type='instant', spin='0')
                folder, file = refs[element.symbol_hash, element.frame]
                ET.SubElement(obj, 'object', folder=str(folder), file=str(file), angle=_number(-inner))
                objects.append(obj)
            for order, event in enumerate(frame.events):
                event_keys = events.setdefault(event, [])
                event_keys.append(ET.Element('key', id=str(len(event_keys)), time=time, dst_order=str(order)))
        for (layer, occurrence), (track_id, bones, objects) in tracks.items():
            bone = ET.SubElement(animation, 'timeline', id=str(track_id * 2), name=f'__affine_{track_id}', object_type='bone')
            bone.extend(bones)
            obj = ET.SubElement(animation, 'timeline', id=str(track_id * 2 + 1),
                                name=_name(layer, names, 'layer', warnings), dst_hash=str(layer))
            obj.extend(objects)
        for event, event_keys in events.items():
            node = ET.SubElement(animation, 'eventline', id=str(event),
                                 name=_name(event, names, 'event', warnings), dst_hash=str(event))
            node.extend(event_keys)


def decompile_zip_to_directory(input_zip, output_directory, **options):
    """只发布到新目录。失败前不创建目标；发布失败显式留下可检查的部分目录。"""
    dest = Path(os.path.abspath(output_directory))
    if os.path.lexists(dest):
        raise ValueError('Output already exists; choose a new directory')
    result = decompile_zip(input_zip, **options)
    dest.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix='.anim-decompile-', dir=dest.parent))
    try:
        for name, payload in result.files.items():
            target = stage / archive_path(name)
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open('xb') as stream:
                stream.write(payload)
        # mkdir(exist_ok=False) 是排他预留；不使用会覆盖已有空目录的 POSIX rename。
        dest.mkdir()
        try:
            for child in stage.iterdir():
                child.rename(dest / child.name)
        except OSError as error:
            raise OSError(f'Could not finish output; inspect partial directory {dest}: {error}') from error
        return Published(result.build_name, result.animations, result.images, result.warnings,
                         dest, dest / ((options.get('out_name') or result.build_name) + '.scml'))
    finally:
        shutil.rmtree(stage)
