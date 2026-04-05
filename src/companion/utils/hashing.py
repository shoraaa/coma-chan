from __future__ import annotations

import hashlib
from pathlib import Path


def metadata_fingerprint(path: Path) -> str:
    stat_result = path.stat()
    payload = f"{path.name}:{stat_result.st_size}:{stat_result.st_mtime_ns}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
