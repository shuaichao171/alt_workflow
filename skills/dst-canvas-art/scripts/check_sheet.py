"""Validate a row-major PNG sheet against its declared grid and optional pose PNGs."""

import argparse
from pathlib import Path

try:
    from PIL import Image
except ImportError:
    raise SystemExit("This check requires Pillow. Install it in your Python environment.")


def positive_int(text):
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("expected a positive integer")
    return value


def visible_bytes(image):
    """Keep full RGBA precision except for color hidden behind zero alpha."""
    rgba = image.convert("RGBA")
    transparent = rgba.getchannel("A").point([255] + [0] * 255)
    rgba.paste((0, 0, 0, 0), mask=transparent)
    return rgba.tobytes()


def read_pose(path, cell):
    if path is None:
        return None
    with Image.open(path) as image:
        if image.format != "PNG" or image.size != cell:
            raise ValueError(f"{path} must be a {cell[0]} x {cell[1]} PNG")
        return visible_bytes(image)


def check_sheet(options):
    cell = tuple(options.cell)
    cell_w, cell_h = cell
    before = read_pose(options.first, cell)
    after = read_pose(options.last, cell)
    if options.cut and (before is None or after is None):
        raise ValueError("--cut requires --first and --last")
    if options.cut and before == after:
        raise ValueError("a visible cut requires two visually distinct poses")

    with Image.open(options.sheet) as sheet:
        if sheet.format != "PNG":
            raise ValueError("the sheet must be a PNG")
        if sheet.width % cell_w or sheet.height % cell_h:
            raise ValueError(f"sheet size {sheet.size} is not divisible by cell size {cell}")
        columns, rows = sheet.width // cell_w, sheet.height // cell_h
        count = options.frames if options.frames is not None else columns * rows
        if count > columns * rows:
            raise ValueError(f"{count} frames exceed the {columns * rows} available cells")
        if options.cut and count < 2:
            raise ValueError("a cut needs at least two frames")
        sheet.load()
        seen_after = False
        for i in range(count):
            check_first = i == 0 and before is not None
            check_last = i == count - 1 and after is not None
            if not (options.cut or check_first or check_last):
                continue
            x = (i % columns) * cell_w
            y = (i // columns) * cell_h
            value = visible_bytes(sheet.crop((x, y, x + cell_w, y + cell_h)))
            if check_first and value != before:
                raise ValueError("frame 1 differs from the first pose")
            if check_last and value != after:
                raise ValueError(f"frame {count} differs from the last pose")
            if options.cut:
                if value == after:
                    seen_after = True
                elif value != before:
                    raise ValueError(f"frame {i + 1} contains an intermediate pose")
                elif seen_after:
                    raise ValueError(f"frame {i + 1} returns to the first pose after the cut")
    return count, columns, rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sheet", type=Path, help="PNG sprite sheet, read left to right by row")
    parser.add_argument("--cell", type=positive_int, nargs=2, required=True, metavar=("WIDTH", "HEIGHT"))
    parser.add_argument("--frames", type=positive_int, help="active cells, defaults to the full grid")
    parser.add_argument("--first", type=Path, metavar="PNG", help="expected first full-frame pose")
    parser.add_argument("--last", type=Path, metavar="PNG", help="expected last full-frame pose")
    parser.add_argument("--cut", action="store_true", help="require a single change between the two poses")
    options = parser.parse_args()
    try:
        count, columns, rows = check_sheet(options)
    except (OSError, ValueError) as error:
        parser.exit(1, f"FAIL: {error}\n")
    print(f"OK: {count} frame(s), {columns} x {rows} grid, {options.cell[0]} x {options.cell[1]} px per cell")


if __name__ == "__main__":
    main()
