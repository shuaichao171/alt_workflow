"""Codex CLI 后端：走用户已登录的 ChatGPT / Codex 账号额度，不需要 API 密钥。

- codex_image：让 Codex 用内置生图工具出图，只接收本次独占目录中的显式导出。
- codex_text ：把图片和问题交给 Codex，返回它的最终回复（识图、问答）。

提示词通过 stdin 传入，避免 Windows 命令行转义问题。不读取 ~/.codex 下的登录凭据。
"""
import contextlib
import os
import shutil
import stat
import subprocess
import time
import uuid
from pathlib import Path

from .common import OUTPUT_DIR, BackendError, output_name

IMAGE_LOCK = OUTPUT_DIR / "_runs" / ".codex_image.lock"


@contextlib.contextmanager
def _image_lock(timeout):
    """本脚本的生图调用排队，避免同时占用多个生图任务；产物归属另由独占目录保证。
    超过 timeout+60 秒未释放的锁视为上次异常退出留下的，直接接管。"""
    IMAGE_LOCK.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.time() + timeout
    while True:
        try:
            fd = os.open(IMAGE_LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            break
        except FileExistsError:
            try:
                if time.time() - IMAGE_LOCK.stat().st_mtime > timeout + 60:
                    IMAGE_LOCK.unlink()
                    continue
            except FileNotFoundError:
                continue
            if time.time() > deadline:
                raise BackendError(f"另一个 codex_image 任务仍在运行（锁 {IMAGE_LOCK}），等待超时")
            time.sleep(2)
    try:
        yield
    finally:
        with contextlib.suppress(FileNotFoundError):
            IMAGE_LOCK.unlink()


def _exe(cfg):
    exe = shutil.which(cfg.get("exe", "codex"))
    if not exe:
        raise BackendError("找不到 codex 命令（npm i -g @openai/codex 并登录）")
    return exe


def check(cfg, ctx):
    try:
        exe = _exe(cfg)
    except BackendError as e:
        return str(e)
    try:  # 快速预检登录状态，避免未登录时白等一次完整运行才发现
        proc = subprocess.run([exe, "login", "status"], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=15)
    except (subprocess.TimeoutExpired, OSError):
        return None  # 无法快速确认，放行到运行阶段再验证
    if proc.returncode == 0:
        return None
    lines = (proc.stdout or proc.stderr or "").strip().splitlines()
    first = lines[0] if lines else f"退出码 {proc.returncode}"
    if "usage" in first.lower() or "unrecognized" in first.lower():
        return None  # 旧版 CLI 没有 login status 子命令，无法预检
    return f"Codex CLI 未登录或不可用：{first}"


def _run(cfg, ctx, prompt, sandbox, backend, *, run_dir=None):
    run_dir = run_dir if run_dir is not None else ctx.run_dir(backend)
    last_msg = run_dir / "last_message.txt"
    cmd = [_exe(cfg), "exec", "--skip-git-repo-check", "-s", sandbox, "-C", str(run_dir)]
    if cfg.get("model"):
        cmd += ["-m", cfg["model"]]
    cmd += [f"--image={Path(p).resolve()}" for p in ctx.images]
    cmd += ["-o", str(last_msg), "-"]  # "-"：从 stdin 读提示词

    if ctx.dry_run:
        return run_dir, None, {"dry_run": cmd, "stdin": prompt}

    try:
        proc = subprocess.run(cmd, input=prompt, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=ctx.timeout, cwd=run_dir)
    except subprocess.TimeoutExpired:
        raise BackendError(f"codex 超时（{ctx.timeout} 秒）")
    (run_dir / "codex_stdout.txt").write_text(proc.stdout or "", encoding="utf-8")
    (run_dir / "codex_stderr.txt").write_text(proc.stderr or "", encoding="utf-8")
    reply = last_msg.read_text(encoding="utf-8", errors="replace").strip() if last_msg.exists() else ""
    if proc.returncode != 0 and (backend == "codex_image" or not reply):
        tail = (proc.stderr or proc.stdout or "").strip()[-800:]
        raise BackendError(f"codex 退出码 {proc.returncode}: {tail}")
    return run_dir, reply, None


def _image_delivery(run_dir):
    """原子创建本次私有交付目录，不从共享缓存或最终回复文本推测文件归属。"""
    delivery = run_dir / ("image_delivery_" + uuid.uuid4().hex)
    delivery.mkdir(exist_ok=False)
    target = delivery / "image.png"
    instruction = (
        "\n\nDelivery requirements:\n"
        "After generating the image, export or copy ONLY the image produced by this tool call to:\n"
        + str(target.resolve()) + "\n"
        "Use the exact artifact returned by your image-generation tool. Do not search a shared image "
        "directory or select images by modification time. Do not copy an input/reference image as output. "
        "The delivery must be a regular, nonempty PNG file, not a symbolic link or junction. "
        "You may write that delivery file; leave other existing files unchanged. "
        "If generation or export is unavailable, report failure and leave the delivery path absent."
    )
    return target, instruction


def _check_delivery(target, run_dir):
    # 检查交付文件和本次目录，拒绝把链接到共享缓存的文件误当作独占产物。
    for path in (target, target.parent, run_dir):
        try:
            info = path.lstat()
        except OSError:
            raise BackendError("Codex 没有交付可读取的本次图片；不从共享目录选择替代图片") from None
        if (stat.S_ISLNK(info.st_mode)
                or getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)):
            raise BackendError("本次图片交付路径是链接或重解析点，无法确认归属")
        if path == target and (not stat.S_ISREG(info.st_mode) or not info.st_size or info.st_nlink != 1):
            raise BackendError("本次图片必须是独立、非空的普通文件")
    if target.resolve().parent != target.parent.resolve() or not target.resolve().is_relative_to(run_dir.resolve()):
        raise BackendError("本次图片交付路径越出运行目录")
    # PNG 签名只是格式预检；像素内容与观感仍由调用者的图片检查/复核负责。
    with target.open("rb") as image:
        if image.read(8) != b"\x89PNG\r\n\x1a\n":
            raise BackendError("本次图片交付文件不是 PNG")


def _copy_delivery(ctx, target):
    # 即使两次调用同秒完成且提示词相同，交付到用户目录时也不覆盖前一任务。
    name = output_name(ctx, 0, 1, ".png")
    run_id = target.parent.name.removeprefix("image_delivery_")
    destination = name.with_name(f"{name.stem}_{run_id}.png")
    with target.open("rb") as source, destination.open("xb") as output:
        shutil.copyfileobj(source, output)
    return str(destination)


def run_image(cfg, ctx):
    prompt = cfg.get("prompt_template", "{prompt}").format(prompt=ctx.prompt)
    if ctx.images:
        prompt += "\n\n" + cfg.get("reference_note", "Use the attached image(s) as reference.")
    if ctx.transparent:
        prompt += "\n\n" + cfg.get("transparent_suffix", "Use a TRANSPARENT background.")

    with contextlib.nullcontext() if ctx.dry_run else _image_lock(ctx.timeout):
        run_dir = ctx.run_dir("codex_image")
        target, instruction = _image_delivery(run_dir)
        run_dir, reply, dry = _run(cfg, ctx, prompt + instruction,
                                  cfg.get("sandbox", "workspace-write"), "codex_image", run_dir=run_dir)
        if dry:
            return dry
        _check_delivery(target, run_dir)
        delivered = _copy_delivery(ctx, target)
        ctx.finish_run(run_dir)
        return {"files": [delivered], "text": reply, "run_dir": str(run_dir)}


def run_text(cfg, ctx):
    prompt = cfg.get("prompt_template", "{prompt}").format(prompt=ctx.prompt)
    run_dir, reply, dry = _run(cfg, ctx, prompt, cfg.get("sandbox", "read-only"), "codex_text")
    if dry:
        return dry
    if not reply:
        raise BackendError("codex 没有返回内容")
    ctx.finish_run(run_dir)
    return {"text": reply, "run_dir": str(run_dir)}


BACKENDS = {
    "codex_image": (check, run_image),
    "codex_text": (check, run_text),
}
