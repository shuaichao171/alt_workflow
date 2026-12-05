"""Identity preflight and single-file replacement for conversion CLIs.

Independent existing outputs can be replaced, including a symlink directory entry
(its former target is not written). Callers must finish all generation first.
Concurrent path/parent replacement and multi-file transactions are not supported.
"""
import os
from pathlib import Path
import tempfile


def check_output_identities(source, outputs):
    """Reject source/output and output/output aliases, including existing hardlinks."""
    paths = [Path(source), *(Path(path) for path in outputs)]
    identities = []
    for index, path in enumerate(paths):
        try:
            resolved = path.resolve(strict=index == 0)
        except RuntimeError as error:  # pathlib before Python 3.13: symlink loop.
            raise ValueError('cannot resolve conversion input/output path') from error
        try:
            info = path.stat()
        except FileNotFoundError:
            if index == 0:
                raise
            info = None
        for previous, previous_info in identities:
            if resolved == previous or (info is not None and previous_info is not None
                                       and os.path.samestat(info, previous_info)):
                raise ValueError('input and all output paths must refer to distinct files')
        identities.append((resolved, info))


def write_bytes_atomic(destination, data, *, preflight):
    """Flush a private same-directory temporary file, then replace one output entry."""
    preflight()
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='wb', prefix='.conversion-', suffix='.tmp',
                                         dir=destination.parent, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        preflight()
        os.replace(temporary, destination)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
