"""SCML 编译用区域切分与多页图集；移植 dst-lan regions.ts/atlas.ts (MIT-0)。

4×4 压缩块对齐、默认 4px 间距、pow2 页。摆放为确定性等价实现，不声称
恢复原应用随机化的图集启发式。已有通用 ShelfPacker 的 API 保持不变。
"""
from dataclasses import dataclass, field


def split_edges(size):
    edges = [0, size]
    while True:
        out = [0]
        for a, b in zip(edges, edges[1:]):
            if b - a > 32:
                out.append(a + (b - a) // 2)
            out.append(b)
        if len(out) == len(edges):
            return out
        edges = out


def image_regions(rgba, width, height):
    xs, ys = split_edges(width), split_edges(height)
    nx, ny = len(xs) - 1, len(ys) - 1
    kinds = []
    for ay, by in zip(ys, ys[1:]):
        for ax, bx in zip(xs, xs[1:]):
            partial = solid = False
            for y in range(ay, by):
                for x in range(ax, bx):
                    alpha = rgba[(y * width + x) * 4 + 3]
                    partial |= 0 < alpha < 255
                    solid |= alpha == 255
                    if partial and solid:
                        break
                if partial and solid:
                    break
            kinds.append(2 if partial else 1 if solid else 0)
    rects = []
    for kind in (1, 2):
        used = set()
        for y in range(ny):
            for x in range(nx):
                if (x, y) in used or kinds[y * nx + x] != kind:
                    continue
                x1, y1 = x, y
                while x1 + 1 < nx and (x1 + 1, y) not in used and kinds[y * nx + x1 + 1] == kind:
                    x1 += 1
                while y1 + 1 < ny and all((xx, y1 + 1) not in used and kinds[(y1 + 1) * nx + xx] == kind
                                          for xx in range(x, x1 + 1)):
                    y1 += 1
                used.update((xx, yy) for yy in range(y, y1 + 1) for xx in range(x, x1 + 1))
                rects.append((xs[x], ys[y], xs[x1 + 1] - xs[x], ys[y1 + 1] - ys[y]))
    return rects


def pow2(value):
    return max(16, 1 << (value - 1).bit_length())


@dataclass
class Page:
    index: int
    width: int
    height: int
    cells: list = field(default_factory=list)
    placements: dict = field(default_factory=dict)

    @property
    def name(self):
        return f'atlas-{self.index}.tex'

    def layout(self, pad):
        for padding in (pad, 0):
            x = y = shelf = 0
            placed = {}
            for name, width, height in self.cells:
                cw, ch = (width + 3) // 4 * 4 + padding, (height + 3) // 4 * 4 + padding
                if x + cw > self.width:
                    x, y, shelf = 0, y + shelf, 0
                if cw > self.width or y + ch > self.height:
                    break
                placed[name] = (x, y, width, height)
                x, shelf = x + cw, max(shelf, ch)
            else:
                self.placements = placed
                return True
        return False

    def add(self, cell, limit, pad):
        self.cells.append(cell)
        if self.layout(pad):
            return True
        old_w, old_h = self.width, self.height
        # 与源实现保持一次扩展再重排的规则；放不下则开新页。
        if self.width <= self.height:
            self.width *= 2
        else:
            self.height *= 2
        if max(self.width, self.height) <= limit and self.layout(pad):
            return True
        self.width, self.height = old_w, old_h
        self.cells.pop()
        return False


def pack_atlas(items, limit=2048, pad=4):
    if not isinstance(limit, int) or limit < 16 or limit > 8192 or limit & (limit - 1):
        raise ValueError('Atlas size limit must be a power of two from 16 to 8192')
    if not isinstance(pad, int) or not 0 <= pad <= 64 or pad % 4:
        raise ValueError('Atlas padding must be a multiple of 4 from 0 to 64')
    if not items:
        return []
    if len({name for name, _, _ in items}) != len(items):
        raise ValueError('Duplicate atlas item')
    items = sorted(items, key=lambda item: (-item[2], -item[1]))
    width, height = pow2(max(item[1] for item in items)), pow2(max(item[2] for item in items))
    if width > limit or height > limit or min(min(w, h) for _, w, h in items) < 1:
        raise ValueError('Texture exceeds size limit')
    pages = [Page(0, width, height)]
    for item in items:
        if not any(page.add(item, limit, pad) for page in pages):
            page = Page(len(pages), width, height)
            if not page.add(item, limit, pad):
                raise ValueError('Texture exceeds size limit')
            pages.append(page)
    return pages
