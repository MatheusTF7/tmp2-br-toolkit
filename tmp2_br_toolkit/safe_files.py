"""Small file helpers shared by backup and apply: hashing and atomic replacement."""

import hashlib
import os
import stat
from pathlib import Path
from uuid import uuid4


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def atomic_write(path: Path, data: bytes, *, read_only: bool = False) -> None:
    """Write ``data`` next to ``path`` and move it into place, so readers never see a partial file."""
    temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        with temporary.open("xb") as target:
            target.write(data)
            target.flush()
            os.fsync(target.fileno())
        if read_only:
            os.chmod(temporary, stat.S_IREAD)
        if path.exists() and not os.access(path, os.W_OK):
            os.chmod(path, stat.S_IREAD | stat.S_IWRITE)
        os.replace(temporary, path)
    except BaseException:
        if temporary.exists():
            os.chmod(temporary, stat.S_IREAD | stat.S_IWRITE)
            temporary.unlink()
        raise
