"""只轮换有完成记录的子代理缓存，不递归删除工作目录中的未知文件。"""
import json
import re
import stat
import sys

MARKER = ".altwf-completed.json"
RUN_NAME = re.compile(r"\d{8}_\d{6}_\d{6}_.+_[a-f0-9]{32}")
LOGS = {"last_message.txt", "codex_stdout.txt", "codex_stderr.txt"}


def _plain(path, directory=False):
    info = path.lstat()
    check = stat.S_ISDIR if directory else stat.S_ISREG
    if (not check(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400
            or (not directory and info.st_nlink != 1)):
        raise ValueError(f"非常规目录或文件、链接或重解析点：{path}")
    return info


def directory_id(path):
    info = _plain(path, directory=True)
    return [info.st_dev, info.st_ino]


def _file_id(path):
    info = _plain(path)
    return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns]


def _manifest(run):
    """由实际目录反推可管理文件，绝不把标记内容当作删除路径。"""
    records = {}
    for entry in run.iterdir():
        if entry.name == MARKER:
            continue
        if re.fullmatch(r"image_delivery_[a-f0-9]{32}", entry.name):
            records[entry.name] = directory_id(entry)
            image = entry / "image.png"
            if list(entry.iterdir()) != [image]:
                raise ValueError(f"交付目录含未知内容：{entry}")
            entry = image
        elif entry.name not in LOGS:
            raise ValueError(f"运行目录含未知内容：{entry}")
        records[entry.relative_to(run).as_posix()] = _file_id(entry)
    return records


def complete(run, identity):
    try:
        directory_id(run.parent.parent)
        directory_id(run.parent)
        if directory_id(run) != identity:
            raise ValueError("运行目录已替换")
        data = {"name": run.name, "id": identity, "entries": _manifest(run)}
        with (run / MARKER).open("x", encoding="utf-8") as f:
            json.dump(data, f)
    except (OSError, ValueError) as exc:
        print(f"保留运行目录 {run}，无法记录完成状态：{exc}", file=sys.stderr)


def _remove_completed(run):
    directory_id(run.parent.parent)
    directory_id(run.parent)
    identity = directory_id(run)
    marker = run / MARKER
    marker_id = _file_id(marker)
    if marker_id[2] > 8192:
        raise ValueError("完成标记过大")
    data = json.loads(marker.read_text(encoding="utf-8"))
    entries = _manifest(run)
    if data != {"name": run.name, "id": identity, "entries": entries}:
        raise ValueError("归属或内容已改变")
    # 仅移除核实过的文件，最后用非递归 rmdir，保留检查后新出现的内容。
    for name in sorted(entries, reverse=True):
        if directory_id(run) != identity:
            raise ValueError("运行目录已替换")
        path = run / name
        if "/" in name and directory_id(path.parent) != entries[path.parent.name]:
            raise ValueError("交付目录已替换")
        if name.startswith("image_delivery_") and "/" not in name:
            if directory_id(path) != entries[name]:
                raise ValueError("交付目录已替换")
            path.rmdir()
        else:
            if _file_id(path) != entries[name]:
                raise ValueError(f"文件已改变：{path}")
            path.unlink()
    if directory_id(run) != identity or _file_id(marker) != marker_id:
        raise ValueError("运行目录或完成标记已替换")
    marker.unlink()
    run.rmdir()
    try:
        run.lstat()
    except FileNotFoundError:
        return
    raise OSError("删除后目录仍然存在")


def prune(runs, keep):
    if keep < 0:
        return
    try:
        completed = []
        for run in runs.iterdir():
            if not RUN_NAME.fullmatch(run.name):
                continue
            try:
                directory_id(run)
                _plain(run / MARKER)
                completed.append(run)
            except FileNotFoundError:
                continue
            except (OSError, ValueError) as exc:
                print(f"跳过运行目录 {run}：{exc}", file=sys.stderr)
    except OSError as exc:
        print(f"未能检查历史目录 {runs}：{exc}", file=sys.stderr)
        return
    for run in sorted(completed, reverse=True)[keep:]:
        try:
            _remove_completed(run)
        except (OSError, ValueError) as exc:
            print(f"历史目录清理未完成，请检查 {run}：{exc}", file=sys.stderr)
