"""Whole-file writes shared by the draft and PDF steps."""
import os
import tempfile


def write_atomic(path, content) -> None:
    """Replace path only once all of content is on disk.

    WHY: a write cut short by a full disk destroyed the last good draft, and the PDF step
    then made an issue with no stories out of the stump (ticket 204).
    """
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    binary = isinstance(content, bytes)
    handle, temporary = tempfile.mkstemp(dir=folder, prefix=f".{os.path.basename(path)}.", suffix=".tmp")
    try:
        with os.fdopen(handle, "wb" if binary else "w") as f:
            f.write(content)
        os.chmod(temporary, 0o664)
        os.replace(temporary, path)
    except BaseException:
        if os.path.exists(temporary):
            os.unlink(temporary)
        raise
