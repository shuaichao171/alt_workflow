"""独立审计 LIB/builds/<build>/<build>.scml；只写报告和部件预览。"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import math
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path, PurePosixPath
from typing import Any

from PIL import Image, ImageDraw, ImageFont


AUDIT_NAME = "_reference_audit.json"
SHEET_NAME = "_contact_sheet.png"
SCHEMA_VERSION = 1
BACKGROUND = (239, 235, 225, 255)
TEXT_COLOR = (39, 37, 34, 255)


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def scoped_path(root: Path, relative: str) -> Path:
    """禁止绝对路径、越界、反斜杠和 NTFS alternate data streams。"""
    logical = PurePosixPath(relative)
    if not relative or logical.is_absolute() or ".." in logical.parts or "\\" in relative or ":" in relative:
        raise ValueError(f"Unsafe relative path: {relative!r}")
    resolved = root.joinpath(*logical.parts).resolve()
    if not resolved.is_relative_to(root.resolve()):
        raise ValueError(f"Path escapes build directory: {relative!r}")
    return resolved


def add_issue(report: dict[str, Any], severity: str, code: str, context: str, message: str) -> None:
    report["issues"].append({"severity": severity, "code": code, "context": context, "message": message})


def read_integer(value: str | None) -> int | None:
    try:
        return int(value) if value is not None else None
    except ValueError:
        return None


def check_ids(document: ET.Element, report: dict[str, Any]) -> None:
    """ID 按父节点和节点种类分作用域，bone_ref 与 object_ref 不混算。"""
    required = {"folder", "file", "entity", "animation", "timeline", "key", "bone_ref", "object_ref"}
    for parent in document.iter():
        seen: dict[str, set[int]] = {}
        for child in parent:
            if child.tag not in required and "id" not in child.attrib:
                continue
            identifier = read_integer(child.get("id"))
            context = f"{parent.tag}[{parent.get('id', '-')}]/{child.tag}[{child.get('id', '?')}]"
            if identifier is None or identifier < 0:
                add_issue(report, "error", "invalid_id", context, "Missing or invalid nonnegative integer ID")
                continue
            identifiers = seen.setdefault(child.tag, set())
            if identifier in identifiers:
                add_issue(report, "error", "duplicate_id", context, "Duplicate ID in the same parent/type scope")
            identifiers.add(identifier)


def text_font(size: int = 12) -> ImageFont.ImageFont:
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def fit_text(draw: ImageDraw.ImageDraw, text: str, width: int, font: ImageFont.ImageFont) -> str:
    if draw.textbbox((0, 0), text, font=font)[2] <= width:
        return text
    while text and draw.textbbox((0, 0), text + "...", font=font)[2] > width:
        text = text[:-1]
    return text + "..."


def placeholder(text: str) -> Image.Image:
    image = Image.new("RGBA", (136, 132), BACKGROUND)
    draw = ImageDraw.Draw(image)
    draw.rectangle((1, 1, 134, 130), outline=(170, 163, 150, 255))
    draw.text((10, 55), text, fill=(130, 54, 38, 255), font=text_font())
    return image


def make_thumbnail(image: Image.Image, bbox: tuple[int, int, int, int] | None) -> Image.Image:
    if bbox is None:
        return placeholder("EMPTY ALPHA")
    result = image.crop(bbox)
    result.thumbnail((136, 132), Image.Resampling.LANCZOS)
    return result


def contact_sheet(build: str, tiles: list[dict[str, Any]]) -> Image.Image:
    columns, cell_width, cell_height = 8, 180, 190
    rows = max(1, math.ceil(len(tiles) / columns))
    canvas = Image.new("RGBA", (columns * cell_width, 65 + rows * cell_height), BACKGROUND)
    draw = ImageDraw.Draw(canvas)
    font = text_font()
    draw.text((16, 12), f"{build} / REFERENCED PNG PARTS", fill=TEXT_COLOR, font=text_font(17))
    draw.text((16, 38), "Individual parts only; not an assembled character or animation preview.", fill=TEXT_COLOR, font=font)
    if not tiles:
        draw.text((16, 90), "No referenced PNG parts available.", fill=TEXT_COLOR, font=font)
    for index, tile in enumerate(tiles):
        x, y = (index % columns) * cell_width, 65 + (index // columns) * cell_height
        draw.rectangle((x + 3, y + 3, x + cell_width - 4, y + cell_height - 4), outline=(209, 202, 188, 255))
        image = tile["thumbnail"]
        canvas.alpha_composite(image, (x + (cell_width - image.width) // 2, y + 7 + (132 - image.height) // 2))
        label = f"{tile['symbol']} / frame {tile['file_id']}"
        draw.text((x + 9, y + 146), fit_text(draw, label, 161, font), fill=TEXT_COLOR, font=font)
        filename = PurePosixPath(tile["file"]).name
        draw.text((x + 9, y + 163), fit_text(draw, filename, 161, font), fill=TEXT_COLOR, font=font)
    return canvas.convert("RGB")


def audit_png(build_dir: Path, folder: ET.Element, file: ET.Element, report: dict[str, Any]) -> tuple[dict[str, Any], Image.Image]:
    relative = file.get("name", "")
    symbol = folder.get("name", f"folder_{folder.get('id', '?')}")
    entry: dict[str, Any] = {
        "symbol": symbol, "folder_id": folder.get("id"), "file_id": file.get("id"),
        "file": relative, "declared_size": [read_integer(file.get("width")), read_integer(file.get("height"))],
        "exists": False, "decoded": False, "sha256": None, "issues": [],
    }
    try:
        pivot = [float(file.get("pivot_x", "0")), float(file.get("pivot_y", "1"))]
        if not all(math.isfinite(value) for value in pivot):
            raise ValueError("Non-finite pivot")
        entry["pivot"] = pivot
        entry["pivot_outside_canvas"] = any(value < 0 or value > 1 for value in pivot)
    except ValueError as exc:
        entry["pivot"] = None
        entry["pivot_outside_canvas"] = False
        add_issue(report, "error", "invalid_pivot", relative, str(exc))
    declared = entry["declared_size"]
    if any(value is None or value <= 0 for value in declared):
        add_issue(report, "error", "invalid_declared_size", relative, "PNG dimensions must be positive integers")
    try:
        path = scoped_path(build_dir, relative)
        if PurePosixPath(relative).suffix.lower() != ".png":
            raise ValueError("Referenced file does not use the PNG extension")
    except ValueError as exc:
        entry["issues"].append("unsafe_or_non_png_path")
        add_issue(report, "error", "unsafe_or_non_png_path", relative, str(exc))
        return entry, placeholder("UNSAFE PATH")
    if not path.is_file():
        entry["issues"].append("missing_png")
        add_issue(report, "error", "missing_png", relative, "Referenced PNG is missing")
        return entry, placeholder("MISSING PNG")
    entry["exists"] = True
    try:
        data = path.read_bytes()
        entry["sha256"] = digest(data)
        entry["byte_size"] = len(data)
        with Image.open(io.BytesIO(data)) as verified:
            if verified.format != "PNG":
                raise ValueError(f"Image format is {verified.format}, not PNG")
            verified.verify()
        with Image.open(io.BytesIO(data)) as opened:
            opened.load()  # 解码全部像素，而不是只读取 IHDR 尺寸。
            entry["mode"] = opened.mode
            entry["has_alpha"] = "A" in opened.getbands() or "transparency" in opened.info
            image = opened.convert("RGBA")
        entry["decoded"] = True
        entry["actual_size"] = list(image.size)
        if entry["actual_size"] != declared:
            entry["issues"].append("dimension_mismatch")
            add_issue(report, "error", "dimension_mismatch", relative, f"Declared {declared}, decoded {list(image.size)}")
        alpha = image.getchannel("A")
        histogram = alpha.histogram()
        minimum, maximum = alpha.getextrema()
        bbox = alpha.getbbox()
        effective_bbox = alpha.point([0] * 9 + [255] * 247).getbbox()
        entry.update({
            "bbox": list(bbox) if bbox else None,
            "effective_bbox_alpha_gt_8": list(effective_bbox) if effective_bbox else None,
            "alpha_min": minimum, "alpha_max": maximum,
            "visible_pixels": sum(histogram[1:]), "effective_visible_pixels": sum(histogram[9:]),
            "partial_alpha_pixels": sum(histogram[1:255]),
            "blank_alpha": maximum == 0, "effectively_blank_alpha": maximum <= 8,
            "blank_policy": "source blank frames are recorded, not rejected or removed",
        })
        if not entry["has_alpha"]:
            add_issue(report, "warning", "no_alpha_channel", relative, "Source image is treated as opaque; not converted on disk")
        return entry, make_thumbnail(image, bbox)
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        entry["issues"].append("decode_error")
        add_issue(report, "error", "decode_error", relative, f"{type(exc).__name__}: {exc}")
        return entry, placeholder("DECODE ERROR")


def audit_build(build_dir: Path, library: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    name = build_dir.name
    report: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION, "build_name": name,
        "build_directory": build_dir.relative_to(library).as_posix(),
        "scml": {"file": f"{name}.scml", "sha256": None},
        "symbols": [], "files": [], "issues": [],
    }
    tiles: list[dict[str, Any]] = []
    try:
        scml_path = scoped_path(build_dir, f"{name}.scml")
        xml_data = scml_path.read_bytes()
        report["scml"]["sha256"] = digest(xml_data)
        if b"<!DOCTYPE" in xml_data.upper() or b"<!ENTITY" in xml_data.upper():
            raise ValueError("SCML with DTD/entity declarations is not supported")
        document = ET.fromstring(xml_data)
        if document.tag != "spriter_data":
            raise ValueError(f"Unexpected XML root: {document.tag}")
        check_ids(document, report)
        animations = document.findall("./entity/animation")
        mainline_keys = document.findall("./entity/animation/mainline/key")
        timelines = document.findall("./entity/animation/timeline")
        report["scml"].update({
            "entity_count": len(document.findall("entity")), "animation_count": len(animations),
            "animations": [dict(animation.attrib) for animation in animations],
            "mainline_key_count": len(mainline_keys), "timeline_count": len(timelines),
            "bone_ref_count": len(document.findall(".//bone_ref")),
            "object_ref_count": len(document.findall(".//object_ref")),
            "content": "contains_animation_data" if mainline_keys or timelines else "build_only",
        })
        for folder in document.findall("folder"):
            files = folder.findall("file")
            symbol = {"id": folder.get("id"), "name": folder.get("name"), "png_count": len(files), "blank_png_count": 0}
            for file in files:
                entry, thumbnail = audit_png(build_dir, folder, file, report)
                report["files"].append(entry)
                symbol["blank_png_count"] += int(entry.get("effectively_blank_alpha", False))
                tiles.append({"symbol": entry["symbol"], "file_id": entry["file_id"], "file": entry["file"], "thumbnail": thumbnail, "decoded": entry["decoded"], "nonempty": entry.get("effective_visible_pixels", 0) > 0})
            report["symbols"].append(symbol)
    except (OSError, ValueError, ET.ParseError) as exc:
        add_issue(report, "error", "scml_read_error", f"{name}.scml", f"{type(exc).__name__}: {exc}")

    files = report["files"]
    report["counts"] = {
        "symbol_count": len(report["symbols"]), "png_count": len(files),
        "unique_png_paths": len({entry["file"] for entry in files}),
        "decoded_png_count": sum(entry["decoded"] for entry in files),
        "blank_png_count": sum(entry.get("blank_alpha", False) for entry in files),
        "effectively_blank_png_count": sum(entry.get("effectively_blank_alpha", False) for entry in files),
        "outside_pivot_count": sum(entry.get("pivot_outside_canvas", False) for entry in files),
    }
    preferred = next((tile for tile in tiles if tile["file"] == "headbase/headbase-0.png" and tile["decoded"] and tile["nonempty"]), None)
    selected = preferred or next((tile for tile in tiles if tile["decoded"] and tile["nonempty"]), None)
    overview = {
        "build_name": name,
        "file": selected["file"] if selected else None,
        "selection": "headbase-0" if preferred else "first_nonempty_part" if selected else "no_valid_part",
        "thumbnail": selected["thumbnail"] if selected else placeholder("NO VALID PART"),
    }
    report["overview_part"] = {key: value for key, value in overview.items() if key != "thumbnail"}
    errors = sum(issue["severity"] == "error" for issue in report["issues"])
    warnings = sum(issue["severity"] == "warning" for issue in report["issues"])
    report["counts"].update({"error_count": errors, "warning_count": warnings})
    report["passed"] = errors == 0
    report["scope"] = "File/XML/PNG metadata and decode audit only; not visual anatomy, animation, compilation, or game validation."

    # 如果源 SCML 把预览文件当作资产引用，则拒绝覆盖该源文件。
    contact_path = scoped_path(build_dir, SHEET_NAME)
    for entry in files:
        try:
            if scoped_path(build_dir, entry["file"]) == contact_path:
                raise RuntimeError("Contact sheet output collides with a source PNG reference")
        except ValueError:
            continue
    contact_sheet(name, tiles).save(contact_path)
    scoped_path(build_dir, AUDIT_NAME).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report, overview


def heads_overview(items: list[dict[str, Any]], default_only: bool = False) -> Image.Image:
    columns, width, height = 6, 220, 220
    rows = max(1, math.ceil(len(items) / columns))
    canvas = Image.new("RGBA", (columns * width, 72 + rows * height), BACKGROUND)
    draw = ImageDraw.Draw(canvas)
    font = text_font()
    title = "DEFAULT CHARACTER HEAD / PART REFERENCES" if default_only else "REFERENCE PARTS OVERVIEW"
    subtitle = "Ordered by roster characters. These are extracted HEAD/PART references, NOT assembled characters." if default_only else "headbase-0 where available; otherwise one nonempty part. These are NOT assembled characters."
    draw.text((16, 12), title, fill=TEXT_COLOR, font=text_font(19))
    draw.text((16, 39), subtitle, fill=TEXT_COLOR, font=font)
    for index, item in enumerate(items):
        x, y = index % columns * width, 72 + index // columns * height
        draw.rectangle((x + 3, y + 3, x + width - 4, y + height - 4), outline=(209, 202, 188, 255))
        image = item["thumbnail"]
        canvas.alpha_composite(image, (x + (width - image.width) // 2, y + 10 + (140 - image.height) // 2))
        label = f"{item['character_id']} / {item['build_name']}" if "character_id" in item else item["build_name"]
        for offset, text in ((160, label), (177, item["file"] or "No valid part"), (194, item["selection"])):
            draw.text((x + 9, y + offset), fit_text(draw, text, width - 18, font), fill=TEXT_COLOR, font=font)
    return canvas.convert("RGB")


def default_overview(library: Path, items: list[dict[str, Any]], summary: dict[str, Any]) -> None:
    """只采用 roster 中 kind=default 的项，并保持 characters 的原始顺序。"""
    roster_path = scoped_path(library, "roster_plan.json")
    if not roster_path.is_file():
        summary["default_overview"] = {"status": "skipped", "reason": "roster_plan.json is absent"}
        return
    try:
        roster_data = roster_path.read_bytes()
        roster = json.loads(roster_data)
        defaults = [entry for entry in roster["builds"] if entry.get("kind") == "default"]
        lookup = {item["build_name"]: item for item in items}
        chosen: list[dict[str, Any]] = []
        selected_names: set[str] = set()
        for character in roster["characters"]:
            character_id = character["id"]
            relevant = [entry for entry in defaults if entry.get("character_id", entry.get("character")) == character_id]
            for entry in relevant:
                name = entry.get("name", entry.get("build"))
                if not isinstance(name, str) or name in selected_names:
                    raise ValueError(f"Missing or duplicate default build name for {character_id}")
                selected_names.add(name)
                if name not in lookup:
                    summary["issues"].append({"build_name": name, "code": "missing_default_build", "message": "A roster default build has no completed audit"})
                    item = {"build_name": name, "file": None, "selection": "missing_build", "thumbnail": placeholder("MISSING BUILD")}
                else:
                    item = dict(lookup[name])
                item["character_id"] = character_id
                chosen.append(item)
        if len(chosen) != len(defaults):
            raise ValueError("Some default builds are not mapped by the ordered characters list")
        heads_overview(chosen, default_only=True).save(scoped_path(library, "default_heads_overview.png"))
        summary["default_overview"] = {
            "status": "generated", "file": "default_heads_overview.png",
            "roster_sha256": digest(roster_data), "expected_build_count": len(defaults),
            "items": [{key: value for key, value in item.items() if key != "thumbnail"} for item in chosen],
        }
    except (OSError, ValueError, KeyError, TypeError) as exc:
        summary["issues"].append({"code": "default_overview_error", "message": f"{type(exc).__name__}: {exc}"})
        summary["default_overview"] = {"status": "failed"}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library", type=Path, required=True, help="Reference library containing builds/<build>/<build>.scml")
    args = parser.parse_args()
    library = args.library.resolve()
    builds_root = library / "builds"
    if not builds_root.is_dir() or not builds_root.resolve().is_relative_to(library):
        parser.error("--library must contain a local builds/ directory")
    summary: dict[str, Any] = {"schema_version": SCHEMA_VERSION, "scope": "builds/ only; sibling user references are not inspected or modified", "builds": [], "issues": []}
    overview_items: list[dict[str, Any]] = []
    for build_dir in sorted((path for path in builds_root.iterdir() if path.is_dir()), key=lambda path: path.name.casefold()):
        if not build_dir.resolve().is_relative_to(builds_root.resolve()):
            summary["issues"].append({"build_name": build_dir.name, "code": "unsafe_build_directory", "message": "Build directory resolves outside builds/"})
            continue
        try:
            report, overview = audit_build(build_dir, library)
        except (OSError, ValueError, RuntimeError) as exc:
            summary["issues"].append({"build_name": build_dir.name, "code": "audit_output_error", "message": f"{type(exc).__name__}: {exc}"})
            continue
        overview_items.append(overview)
        summary["builds"].append({
            "build_name": report["build_name"], "directory": report["build_directory"],
            "scml": report["scml"], "counts": report["counts"], "passed": report["passed"],
            "audit_file": f"{report['build_directory']}/{AUDIT_NAME}",
            "contact_sheet": f"{report['build_directory']}/{SHEET_NAME}",
            "overview_part": report["overview_part"],
        })
        print(f"{build_dir.name}: {'PASS' if report['passed'] else 'FAIL'}, {report['counts']['symbol_count']} symbols, {report['counts']['png_count']} PNG references, {report['counts']['error_count']} errors", flush=True)
    default_overview(library, overview_items, summary)
    totals: Counter[str] = Counter()
    for build in summary["builds"]:
        totals.update(build["counts"])
    summary["counts"] = dict(totals)
    summary["counts"]["build_count"] = len(summary["builds"])
    summary["counts"]["failed_build_count"] = sum(not build["passed"] for build in summary["builds"])
    summary["counts"]["library_issue_count"] = len(summary["issues"])
    summary["passed"] = not summary["issues"] and all(build["passed"] for build in summary["builds"])
    heads_overview(overview_items).save(scoped_path(library, "heads_overview.png"))
    scoped_path(library, "audit_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"passed": summary["passed"], "counts": summary["counts"]}, ensure_ascii=False, indent=2))
    return 0 if summary["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
