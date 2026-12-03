"""Export an explicit installed-game character build plan into a reference library."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
import time
import zipfile

from decode_dyn import decode_dyn


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def relative_path(root: Path, value: str) -> Path:
    p = PurePosixPath(value)
    if p.is_absolute() or '..' in p.parts or ':' in value or '\\' in value:
        raise ValueError(f'Unsafe relative path: {value}')
    result = root.joinpath(*p.parts).resolve()
    if not result.is_relative_to(root.resolve()):
        raise ValueError('Path escapes root')
    return result


def members(payload: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        items = archive.infolist()
        if len(items) > 20000 or sum(item.file_size for item in items) > 512*1024*1024:
            raise ValueError('Archive exceeds reference import budget')
        names = set()
        result = {}
        for item in items:
            if item.is_dir():
                continue
            name = item.filename.replace('\\', '/')
            p = PurePosixPath(name)
            if p.is_absolute() or '..' in p.parts or ':' in name or name.casefold() in names:
                raise ValueError('Unsafe or duplicate member')
            names.add(name.casefold())
            result[name] = archive.read(item)  # ZipFile checks CRC during read.
        return result


def new_or_identical(path: Path, data: bytes) -> None:
    if path.exists():
        if path.read_bytes() != data:
            raise ValueError(f'Refusing to replace changed file: {path.name}')
        return
    with path.open('xb') as stream:
        stream.write(data)


def prepare(entry: dict, data_root: Path, library: Path, Build: type) -> tuple[Path, dict]:
    source = entry['source']
    if source['storage'] == 'file':
        source_data = relative_path(data_root, source['zip_path']).read_bytes()
    else:
        with zipfile.ZipFile(relative_path(data_root, source['archive_path'])) as archive:
            source_data = archive.read(source['zip_member'])
    if digest(source_data) != source['zip_sha256']:
        raise ValueError('Source ZIP changed after roster planning')
    files = members(source_data)
    build_paths = [name for name in files if PurePosixPath(name).name == 'build.bin']
    if len(build_paths) != 1:
        raise ValueError('Expected exactly one build.bin')
    build_path = build_paths[0]
    build = Build.parse(files[build_path])
    if build.name != entry['name']:
        raise ValueError(f'Build identity mismatch: expected {entry["name"]}, got {build.name}')
    if 'texture_path' in source:
        texture_data = relative_path(data_root, source['texture_path']).read_bytes()
        if digest(texture_data) != source['texture_sha256']:
            raise ValueError('Source texture changed after roster planning')
        texture_files = members(decode_dyn(texture_data))
        for name, payload in texture_files.items():
            if name in files and files[name] != payload:
                raise ValueError('Dynamic package member collision')
            files[name] = payload
    # Keep only this Build and its exact material pages: no gameplay animation package.
    selected = {'build.bin': files[build_path]}
    for material in build.materials:
        path = str(PurePosixPath(build_path).parent / material)
        if path not in files:
            raise ValueError(f'Missing required atlas: {material}')
        selected[material] = files[path]
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(selected):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, selected[name])
    packed = buffer.getvalue()
    package = library / '_sources' / (entry['name'] + '.zip')
    new_or_identical(package, packed)
    provenance = dict(character_id=entry['character_id'], build=build.name, kind=entry['kind'],
                      mode=entry['mode'], source=source, evidence=entry['evidence'],
                      normalized_package=package.relative_to(library).as_posix(),
                      normalized_sha256=digest(packed),
                      material_count=len(build.materials), symbol_count=len(build.symbols),
                      source_frames=sum(len(symbol.frames) for symbol in build.symbols),
                      expanded_frames=sum(frame.duration for symbol in build.symbols for frame in symbol.frames),
                      content_scope='Build textures only; source gameplay animations are intentionally not imported')
    return package, provenance


def export_one(entry: dict, package: Path, provenance: dict, library: Path, skill: Path) -> dict:
    destination = library / 'builds' / entry['name']
    marker = destination / '_source_reference.json'
    if destination.exists():
        if not marker.is_file():
            raise ValueError(f'Existing unverified directory: {entry["name"]}')
        old = json.loads(marker.read_text(encoding='utf-8'))
        if old['normalized_sha256'] != provenance['normalized_sha256']:
            raise ValueError(f'Existing reference source differs: {entry["name"]}')
        return dict(name=entry['name'], status='existing', images=old['exported_images'], warnings=old['warnings'])
    command = [sys.executable, '-X', 'utf8', str(skill/'tools/decompile_anim.py'),
               str(package), str(destination), '--name', entry['name'], '--json']
    result = subprocess.run(command, capture_output=True, text=True, encoding='utf-8')
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or result.stdout.strip())
    summary = json.loads(result.stdout)
    if summary['animations'] != 0 or summary['images'] != provenance['expanded_frames']:
        raise ValueError('Unexpected animation content or exported image count')
    provenance.update(exported_images=summary['images'], warnings=summary['warnings'],
                      scml=entry['name']+'.scml', decoder='dst-asset-tools decompile_anim.py',
                      scml_scope='reconstructed file/canvas/pivot reference; not original editable animation rig')
    marker.write_text(json.dumps(provenance, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    return dict(name=entry['name'], status='exported', images=summary['images'], warnings=summary['warnings'])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data', required=True, type=Path)
    parser.add_argument('--asset-skill', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    default_plan = Path(__file__).with_name('roster_plan.json')
    if not default_plan.is_file():
        default_plan = Path(__file__).resolve().parent.parent / 'roster_plan.json'
    parser.add_argument('--plan', type=Path, default=default_plan)
    parser.add_argument('--jobs', type=int, default=3)
    args = parser.parse_args()
    plan = json.loads(args.plan.read_text(encoding='utf-8'))
    library = args.output.resolve()
    library.mkdir(parents=True, exist_ok=True)
    for directory in ('builds', '_sources'):
        (library/directory).mkdir(exist_ok=True)
    for key, sha in [('scripts_zip', 'scripts_sha256'), ('dynamic_archive', 'dynamic_archive_sha256')]:
        if digest(relative_path(args.data, plan['source_snapshot'][key]).read_bytes()) != plan['source_snapshot'][sha]:
            raise ValueError('Installed source snapshot changed after roster planning')
    sys.path.insert(0, str(args.asset_skill/'code'))
    from build_bin import Build
    new_or_identical(library/'roster_plan.json', args.plan.read_bytes())
    prepared = []
    for entry in plan['builds']:
        if not re.fullmatch(r'[a-z0-9_]+', entry['name']):
            raise ValueError('Unsafe build identifier')
        package, provenance = prepare(entry, args.data, library, Build)
        prepared.append((entry, package, provenance))
    print(f'Prepared {len(prepared)} verified Build packages', flush=True)
    results, failed = [], []
    started = time.monotonic()
    with ThreadPoolExecutor(max_workers=max(1, min(args.jobs, 4))) as pool:
        futures = {pool.submit(export_one, entry, package, provenance, library, args.asset_skill): entry['name']
                   for entry, package, provenance in prepared}
        for future in as_completed(futures):
            name = futures[future]
            try:
                item = future.result()
                results.append(item)
                print(f'{len(results)+len(failed)}/{len(prepared)} {name}: {item["images"]} PNG ({item["status"]})', flush=True)
            except Exception as error:
                failed.append(dict(name=name, error=str(error)))
                print(f'FAILED {name}: {error}', flush=True)
    report = dict(expected_builds=len(prepared), exported_builds=len(results),
                  total_images=sum(item['images'] for item in results),
                  results=sorted(results, key=lambda item: item['name']), failures=failed,
                  elapsed_seconds=round(time.monotonic()-started, 2))
    (library/'extraction_report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    print(json.dumps({k:v for k,v in report.items() if k not in ('results', 'failures')}, ensure_ascii=False), flush=True)
    if failed:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
