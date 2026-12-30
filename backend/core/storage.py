"""Atomic JSON replacement shared by private snapshots, local reports and sync status."""
import json
from pathlib import Path
from tempfile import NamedTemporaryFile


def write_private_json(path: Path, data) -> None:
    """Replace after serialization and a successful close on the same filesystem."""
    raw = json.dumps(data, default=float, allow_nan=False, ensure_ascii=False, separators=(',', ':'))
    tmp = NamedTemporaryFile(dir=path.parent, mode='w', encoding='utf-8', delete=False)
    pending = Path(tmp.name)
    try:
        with tmp:
            tmp.write(raw)
        pending.replace(path)
    finally:
        pending.unlink(missing_ok=True)
