"""SCML 解析与时间线采样；移植 dst-lan anim2/scml.ts、anim.ts、timing.ts (MIT-0)。

只接受可表达的 sprite/bone + linear/instant 子集；非法引用不静默丢弃。
普通工程保留 30fps/33ms 旧采样，dst_* 工程严格按绝对帧网格采样。
"""
from bisect import bisect_right
from dataclasses import dataclass, field
import math
import re
import xml.etree.ElementTree as ET

try:
    from .anim_bin import Anim, AnimBin, AnimFrame, Element, split_facing
    from .klei_hash import klei_hash
except ImportError:
    from anim_bin import Anim, AnimBin, AnimFrame, Element, split_facing
    from klei_hash import klei_hash

MAX_XML = 32 * 1024 * 1024
MAX_NODES = 1000000
MAX_FRAMES = 100000
MAX_ELEMENTS = 1000000
IDENTITY = (1, 0, 0, 1, 0, 0)


def number(node, key, default=None, *, integer=False, minimum=None, maximum=None):
    value = node.get(key)
    if value is None:
        return default
    try:
        result = float(value)
    except (ValueError, OverflowError) as error:
        raise ValueError(f'Invalid {key}') from error
    if (not math.isfinite(result) or integer and not result.is_integer()
            or minimum is not None and result < minimum or maximum is not None and result > maximum):
        raise ValueError(f'Invalid {key}')
    return int(result) if integer else result


def ident(node, key='id', default=None):
    result = number(node, key, default, integer=True, minimum=0, maximum=0xffffffff)
    if result is None:
        raise ValueError(f'Missing {key}')
    return result


def hash_of(node, name):
    return number(node, 'dst_hash', klei_hash(name), integer=True, minimum=0, maximum=0xffffffff)


def unique(items, key, kind):
    result = {}
    for item in items:
        value = key(item)
        if value in result:
            raise ValueError(f'Duplicate {kind}: {value}')
        result[value] = item
    return result


def children(node, tags):
    for child in node:
        if child.tag not in tags:
            raise ValueError(f'Unsupported SCML element: {child.tag}')


@dataclass
class File:
    id: int
    name: str
    pivot_x: float
    pivot_y: float


@dataclass
class Folder:
    id: int
    name: str
    hash: int
    files: dict


@dataclass
class Transform:
    folder: int = 0
    file: int = 0
    x: float = 0
    y: float = 0
    angle: float = 0
    sx: float = 1
    sy: float = 1


@dataclass
class Key:
    id: int
    time: float
    spin: int
    instant: bool
    obj: Transform


@dataclass
class Timeline:
    id: int
    name: str
    hash: int
    bone: bool
    keys: list
    times: list
    key_ids: set


@dataclass
class Reference:
    id: int
    timeline: int
    key: int
    parent: int
    z: float = 0
    dst_z: float = None


@dataclass
class Main:
    time: float
    bones: dict
    objects: list


@dataclass
class Animation:
    name: str
    facing: int
    bank: int
    length: float
    fps: float
    times: list
    mainline: list
    timelines: dict
    precise: bool
    looping: bool
    events: dict = field(default_factory=dict)


@dataclass
class Document:
    folders: dict
    animations: list
    names: dict


def base_layer_name(name):
    return re.sub(r'(?:[-_]\d+)+$', '', name)


def frame_time(index, fps):
    value = index * 1000 / fps
    if not math.isfinite(value) or value > 9007199254740991:
        raise ValueError('SCML timing range exceeded')
    return math.floor(value + .5)


def sampling_plan(node):
    length = number(node, 'length', 1000, minimum=0, maximum=9007199254740991)
    fps = number(node, 'dst_fps')
    count = number(node, 'dst_frame_count', integer=True)
    precise = fps is not None or count is not None
    if not precise:
        count = math.ceil(length / 33) + 1
        if count > MAX_FRAMES:
            raise ValueError('SCML frame budget exceeded')
        return length, 30, [i * 33 for i in range(count)], False
    if fps is None or not 0 < fps <= 1000 or count is None or not 1 <= count <= MAX_FRAMES:
        raise ValueError('Invalid dst_fps/dst_frame_count timing metadata')
    if length != frame_time(count, fps):
        raise ValueError('SCML length differs from original frame metadata')
    return length, fps, [frame_time(i, fps) for i in range(count)], True


def _transform(node):
    return Transform(ident(node, 'folder', 0), ident(node, 'file', 0),
        number(node, 'x', 0), number(node, 'y', 0), number(node, 'angle', 0),
        number(node, 'scale_x', 1), number(node, 'scale_y', 1))


def _timeline(node, folders, length):
    children(node, {'key'})
    keys, kinds = [], set()
    for index, key in enumerate(node):
        children(key, {'object', 'bone'})
        if len(key) != 1:
            raise ValueError('Timeline key must contain exactly one object or bone')
        obj = key[0]
        if node.get('object_type', 'bone' if obj.tag == 'bone' else 'sprite') not in ('sprite', 'bone'):
            raise ValueError('Unsupported timeline object_type')
        kinds.add(obj.tag)
        if obj.tag == 'object':
            folder = ident(obj, 'folder', 0)
            if folder not in folders or ident(obj, 'file', 0) not in folders[folder].files:
                raise ValueError('Timeline references missing folder/file')
            # Object pivot overrides require animated geometry; never silently ignore them.
            if obj.get('pivot_x') is not None or obj.get('pivot_y') is not None:
                file = folders[folder].files[ident(obj, 'file', 0)]
                if (number(obj, 'pivot_x', file.pivot_x) != file.pivot_x
                        or number(obj, 'pivot_y', file.pivot_y) != file.pivot_y):
                    raise ValueError('Animated object pivot overrides are unsupported')
            if number(obj, 'a', 1) != 1:
                raise ValueError('Animated opacity is unsupported')
        curve = key.get('curve_type', 'linear')
        if curve not in ('linear', 'instant'):
            raise ValueError('Unsupported SCML curve_type')
        keys.append(Key(ident(key, default=index), number(key, 'time', 0, minimum=0, maximum=length),
                        number(key, 'spin', 1, integer=True, minimum=-1, maximum=1),
                        curve == 'instant' or key.get('instant') in ('true', '1'), _transform(obj)))
    unique(keys, lambda key: key.id, 'timeline key id')
    if not keys or len(kinds) != 1 or any(a.time >= b.time for a, b in zip(keys, keys[1:])):
        raise ValueError('Empty, mixed or unordered timeline')
    name = node.get('name', '')
    name = name if node.get('dst_hash') is not None else base_layer_name(name)
    return Timeline(ident(node), name, hash_of(node, name),
                    'bone' in kinds, keys, [key.time for key in keys], {key.id for key in keys})


def _references(main, timelines):
    bones, objects = [], []
    for node in main:
        ref = Reference(ident(node), ident(node, 'timeline'), ident(node, 'key'),
                        number(node, 'parent', -1, integer=True, minimum=-1, maximum=0xffffffff),
                        number(node, 'z_index', 0), number(node, 'dst_z'))
        tl = timelines.get(ref.timeline)
        if tl is None or tl.bone != (node.tag == 'bone_ref') or ref.key not in tl.key_ids:
            raise ValueError('Invalid mainline timeline/key reference')
        (bones if node.tag == 'bone_ref' else objects).append(ref)
    bone_map = unique(bones, lambda ref: ref.id, 'bone reference')
    unique(objects, lambda ref: ref.id, 'object reference')
    for ref in bones + objects:
        if ref.parent >= 0 and ref.parent not in bone_map:
            raise ValueError('Missing parent bone')
    # Iterative parent walk avoids recursion on hostile deep hierarchies.
    checked = set()
    for ref in bones:
        parent, chain = ref.id, set()
        while parent >= 0 and parent not in checked:
            if parent in chain:
                raise ValueError('Cyclic bone parents')
            chain.add(parent)
            parent = bone_map[parent].parent
        checked.update(chain)
    return bone_map, objects


def parse_scml(data):
    if isinstance(data, str):
        data = data.encode('utf-8')
    if len(data) > MAX_XML:
        raise ValueError('SCML XML budget exceeded')
    try:
        text = data.decode('utf-8-sig')
        if re.search(r'<!\s*(?:DOCTYPE|ENTITY)', text, re.I):
            raise ValueError('DTD and entities are not allowed in SCML')
        root = ET.fromstring(text)
    except (ET.ParseError, UnicodeError) as error:
        raise ValueError('Invalid SCML XML') from error
    if root.tag != 'spriter_data':
        raise ValueError('Invalid SCML root')
    # Iterative depth limit also protects subsequent ElementTree operations.
    count, stack = 0, [(root, 0)]
    while stack:
        node, depth = stack.pop()
        count += 1
        if count > MAX_NODES or depth > 64:
            raise ValueError('SCML XML node/depth budget exceeded')
        stack.extend((child, depth + 1) for child in node)
    children(root, {'folder', 'entity'})
    folders, names, animations = [], {}, []
    for index, node in enumerate(root.findall('folder')):
        children(node, {'file'})
        name = node.get('name', '')
        files = []
        for i, image in enumerate(node):
            if image.get('type', 'image') != 'image' or not image.get('name'):
                raise ValueError('SCML folder needs named image files')
            files.append(File(ident(image, default=i), image.get('name'),
                              number(image, 'pivot_x', 0), number(image, 'pivot_y', 1)))
        folder = Folder(ident(node, default=index), name, hash_of(node, name),
                        unique(files, lambda file: file.id, 'file id'))
        folders.append(folder)
        names[folder.hash] = name
    unique(folders, lambda folder: folder.hash, 'symbol hash')
    folder_map = unique(folders, lambda folder: folder.id, 'folder id')
    variants, entity_ids = set(), set()
    for index, entity in enumerate(root.findall('entity')):
        children(entity, {'animation', 'obj_info'})
        entity_id = ident(entity, default=index)
        if entity_id in entity_ids:
            raise ValueError('Duplicate entity id')
        entity_ids.add(entity_id)
        bank = hash_of(entity, entity.get('name', 'entity'))
        names[bank] = entity.get('name', 'entity')
        animation_ids = set()
        for ai, node in enumerate(entity.findall('animation')):
            children(node, {'mainline', 'timeline', 'eventline'})
            animation_id = ident(node, default=ai)
            if animation_id in animation_ids:
                raise ValueError('Duplicate animation id')
            animation_ids.add(animation_id)
            length, fps, times, precise = sampling_plan(node)
            old_name, old_facing = split_facing(node.get('name', ''))
            name = node.get('dst_name', old_name)
            facing = number(node, 'dst_facing', old_facing, integer=True, minimum=0, maximum=255)
            variant = bank, name, facing
            if variant in variants:
                raise ValueError('Duplicate bank/name/facing variant')
            variants.add(variant)
            timelines = unique([_timeline(t, folder_map, length) for t in node.findall('timeline')],
                               lambda t: t.id, 'timeline id')
            for timeline in timelines.values():
                if not timeline.bone:
                    names[timeline.hash] = timeline.name
            if len(node.findall('mainline')) != 1:
                raise ValueError('SCML animation needs exactly one mainline')
            main_node = node.find('mainline')
            children(main_node, {'key'})
            mains, main_ids = [], set()
            for mi, key in enumerate(main_node):
                children(key, {'bone_ref', 'object_ref'})
                kid = ident(key, default=mi)
                if kid in main_ids:
                    raise ValueError('Duplicate mainline key id')
                main_ids.add(kid)
                bones, objects = _references(key, timelines)
                mains.append(Main(number(key, 'time', 0, minimum=0, maximum=length), bones, objects))
            if any(a.time >= b.time for a, b in zip(mains, mains[1:])):
                raise ValueError('Unordered mainline')
            if precise and [main.time for main in mains] != times:
                raise ValueError('SCML mainline differs from original frame grid')
            event_order = {}
            sample_times = set(times)
            for event in node.findall('eventline'):
                children(event, {'key'})
                event_hash = hash_of(event, event.get('name', ''))
                names[event_hash] = event.get('name', '')
                for key in event:
                    time = number(key, 'time', 0, minimum=0, maximum=length)
                    if time not in sample_times:
                        raise ValueError('Event time is outside the exported frame grid')
                    entries = event_order.setdefault(time, [])
                    order = number(key, 'dst_order', len(entries), integer=True, minimum=0)
                    entries.append((order, event_hash))
            sampled_events = {}
            for time, events in event_order.items():
                if len({order for order, _ in events}) != len(events):
                    raise ValueError('Duplicate event order')
                sampled_events[time] = [event for _, event in sorted(events)]
            animations.append(Animation(name, facing, bank, length, fps, times, mains, timelines,
                                        precise, node.get('looping', 'true') not in ('false', '0'),
                                        sampled_events))
    return Document(folder_map, animations, names)


def _angle(a, b, t, spin):
    # SCML spin=0 holds the angle; omitted spin defaults to +1.
    if not spin:
        return a
    delta = b - a
    if spin > 0 and delta < 0:
        delta %= 360
    elif spin < 0 and delta > 0:
        delta = -((-delta) % 360)
    return a + delta * t


def animation_time(t, length, looping):
    """Keep legacy 33ms output frames within the SCML playback interval."""
    return t % length if looping and length > 0 else min(t, length)


def sample_track(timeline, t, length, looping=True):
    t = animation_time(t, length, looping)
    keys = timeline.keys
    index = bisect_right(timeline.times, t) - 1
    if index < 0:
        return keys[0].obj
    prev = keys[index]
    if len(keys) == 1 or prev.instant or index == len(keys) - 1 and not looping:
        return prev.obj
    nxt = keys[index + 1] if index + 1 < len(keys) else keys[0]
    span = nxt.time - prev.time if index + 1 < len(keys) else length - prev.time + nxt.time
    if span <= 0:
        return prev.obj
    ratio, a, b = (t - prev.time) / span, prev.obj, nxt.obj
    lerp = lambda x, y: x + (y - x) * ratio
    return Transform(a.folder, a.file, lerp(a.x, b.x), lerp(a.y, b.y),
                     _angle(a.angle, b.angle, ratio, prev.spin), lerp(a.sx, b.sx), lerp(a.sy, b.sy))


def local_matrix(obj):
    angle = math.radians(obj.angle)
    c, s = math.cos(angle), math.sin(angle)
    return c * obj.sx, -s * obj.sx, s * obj.sy, c * obj.sy, obj.x, -obj.y


def compose(m, n):
    return (m[0] * n[0] + m[2] * n[1], m[1] * n[0] + m[3] * n[1],
            m[0] * n[2] + m[2] * n[3], m[1] * n[2] + m[3] * n[3],
            m[0] * n[4] + m[2] * n[5] + m[4], m[1] * n[4] + m[3] * n[5] + m[5])


def sample_animations(doc, corners):
    result, total_elements, total_frames = AnimBin(), 0, 0
    result.hashtab_present = True
    result.hash_table = dict(sorted(doc.names.items()))
    for source in doc.animations:
        animation = Anim(source.name, source.facing, source.bank, source.fps)
        main_times = [main.time for main in source.mainline]
        total_frames += len(source.times)
        if total_frames > MAX_ELEMENTS:
            raise ValueError('Total animation frame budget exceeded')
        for output_time in source.times:
            frame = AnimFrame()
            # Events belong to one exported frame, not the active mainline key.
            # Do not repeat a time-zero event on the extra legacy loop-end frame.
            frame.events = source.events.get(output_time, []).copy()
            total_elements += len(frame.events)
            if total_elements > MAX_ELEMENTS:
                raise ValueError('Animation element/event budget exceeded')
            if not source.mainline:
                animation.frames.append(frame)
                continue
            t = animation_time(output_time, source.length, source.looping)
            main = source.mainline[max(0, bisect_right(main_times, t) - 1)]
            bone_world = {}
            for ref in main.bones.values():
                chain, parent = [], ref.id
                while parent >= 0 and parent not in bone_world:
                    chain.append(main.bones[parent])
                    parent = main.bones[parent].parent
                world = bone_world.get(parent, IDENTITY)
                for bone in reversed(chain):
                    obj = sample_track(source.timelines[bone.timeline], t, source.length, source.looping)
                    world = compose(world, local_matrix(obj))
                    bone_world[bone.id] = world
            bounds, n = [], len(main.objects)
            total_elements += n
            if total_elements > MAX_ELEMENTS:
                raise ValueError('Animation element/event budget exceeded')
            for ref in main.objects:
                tl = source.timelines[ref.timeline]
                obj = sample_track(tl, t, source.length, source.looping)
                folder = doc.folders[obj.folder]
                matrix = compose(bone_world.get(ref.parent, IDENTITY), local_matrix(obj))
                z = ref.dst_z if ref.dst_z is not None else (n - 1 - ref.z) / n * 10 - 5
                frame.elements.append(Element(folder.hash, obj.file, tl.hash, *matrix, z))
                for x, y in corners[folder.id, obj.file]:
                    bounds.append((matrix[0] * x + matrix[2] * y + matrix[4],
                                   matrix[1] * x + matrix[3] * y + matrix[5]))
            frame.elements.sort(key=lambda el: el.z)
            if bounds:
                xs, ys = zip(*bounds)
                frame.x, frame.y = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
                frame.w, frame.h = max(xs) - min(xs), max(ys) - min(ys)
            animation.frames.append(frame)
        result.anims.append(animation)
    return result
