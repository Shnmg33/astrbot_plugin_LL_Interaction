"""双层独立对称会话状态（闭嘴 / 睡觉）与群名片快照持久化。"""
from __future__ import annotations

import copy
from decimal import Decimal
import json
import math
from pathlib import Path
import re
import time

from .tiers import atomic_json, canonical

AXES = ("mute", "sleep")


def parse_duration(text: str) -> int | None:
    if not text:
        return None
    m = re.fullmatch(r"(\d+(?:\.\d+)?|\.\d+)([smhd]?)", text.lower()) if len(text) <= 32 else None
    if not m:
        raise ValueError("时长格式：1.5（分钟）、90s、10m、2h、1d。")
    seconds = Decimal(m[1]) * {"": 60, "s": 1, "m": 60, "h": 3600, "d": 86400}[m[2]]
    if not 1 <= seconds <= 31536000 or seconds != seconds.to_integral_value():
        raise ValueError("时长须为1秒到365天，且能换算成整数秒；不带时长表示永久。")
    return int(seconds)


def human(seconds: int | None) -> str:
    if seconds is None:
        return "永久"
    value = max(0, int(seconds))
    parts = []
    for unit, size in [("天", 86400), ("小时", 3600), ("分", 60), ("秒", 1)]:
        n, value = divmod(value, size)
        if n:
            parts.append(str(n) + unit)
    return "".join(parts) or "0秒"


def render(template: str, **values) -> str:
    return re.sub(r"\{([a-z_]+)\}", lambda m: str(values.get(m[1], m[0])), str(template))


class State:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.data = {"mute": {}, "sleep": {}, "cards": {}}
        if self.path.exists():
            data = json.loads(self.path.read_text(encoding="utf-8-sig"))
            for k in self.data:
                if not isinstance(data.get(k, {}), dict):
                    raise ValueError("无效的会话状态文件")
                self.data[k] = data.get(k, {})

    def save(self) -> None:
        atomic_json(self.path, self.data)

    def active(self, scope: str, axis: str) -> bool:
        entry = self.data[axis].get(canonical(scope))
        return bool(entry and (entry["until"] == -1 or entry["until"] > time.time()))

    def remaining(self, scope: str, axis: str) -> int | None:
        entry = self.data[axis].get(canonical(scope))
        if not self.active(scope, axis):
            return 0
        return None if entry["until"] == -1 else max(1, math.ceil(entry["until"] - time.time()))

    def elapsed(self, scope: str, axis: str) -> int:
        entry = self.data[axis].get(canonical(scope))
        if not entry:
            return 0
        end = time.time() if entry["until"] == -1 else min(time.time(), entry["until"])
        return max(0, int(end - entry["started"]))

    def change(self, scope: str, axis: str, enabled: bool, seconds: int | None = None) -> None:
        before = copy.deepcopy(self.data)
        key = canonical(scope)
        if enabled:
            self.data[axis][key] = {
                "started": time.time(),
                "until": -1 if seconds is None else time.time() + seconds,
            }
        else:
            self.data[axis].pop(key, None)
        try:
            self.save()
        except BaseException:
            self.data = before
            raise
