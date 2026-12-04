"""独立按会话归档的规范化键与原子 JSON 落盘工具。"""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile


def canonical(origin) -> str:
    parts = str(origin).split(":", 2)
    if len(parts) == 3 and parts[1] == "GroupMessage":
        # AstrBot 的群内按用户隔离会话仍属于同一个群。
        parts[2] = parts[2].rsplit("_", 1)[-1]
    return ":".join(parts)


def atomic_json(path, value) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
