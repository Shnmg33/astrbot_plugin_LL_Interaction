"""整合自 pokepro 的戳一戳互动玩法（反戳、QQ 表情回应、随机跟戳、冷却、/戳 指令与 llm_poke_user 工具）。"""
from __future__ import annotations

import asyncio
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
import math
import random
import time
from typing import Any

from astrbot.api import logger

DEFAULT_FACE_POOL: tuple[int, ...] = (
    1, 11, 14, 15, 23, 25, 26, 27, 31, 46, 97, 98,
    18, 265, 266, 267, 271, 287, 312, 352, 427,
)


def _clamp_int(value: Any, default: int, low: int, high: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return max(low, min(high, parsed))


def _clamp_float(value: Any, default: float, low: float, high: float) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    if not math.isfinite(parsed):
        return default
    return max(low, min(high, parsed))


def _parse_face_pool(raw: Any) -> tuple[int, ...]:
    if not isinstance(raw, (list, tuple)):
        return DEFAULT_FACE_POOL
    result: list[int] = []
    for item in raw:
        try:
            fid = int(str(item).strip())
        except (TypeError, ValueError):
            continue
        if fid >= 0:
            result.append(fid)
    return tuple(result) if result else DEFAULT_FACE_POOL


@dataclass(frozen=True)
class PokeGameplaySettings:
    enabled: bool = True
    user_cooldown: float = 10.0
    group_cooldown: float = 2.0
    follow_probability: float = 0.1
    antipoke_weight: int = 10
    antipoke_max_times: int = 5
    face_weight: int = 10
    face_pool: tuple[int, ...] = DEFAULT_FACE_POOL
    face_max_copy_count: int = 3
    llm_weight: int = 10
    max_times: int = 5
    interval: float = 0.5

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any] | None) -> PokeGameplaySettings:
        cfg = data if isinstance(data, Mapping) else {}
        return cls(
            enabled=bool(cfg.get("poke_gameplay_enabled", True)),
            user_cooldown=_clamp_float(cfg.get("poke_user_cooldown", 10.0), 10.0, 0.0, 3600.0),
            group_cooldown=_clamp_float(cfg.get("poke_group_cooldown", 2.0), 2.0, 0.0, 600.0),
            follow_probability=_clamp_float(cfg.get("poke_follow_probability", 0.1), 0.1, 0.0, 1.0),
            antipoke_weight=_clamp_int(cfg.get("poke_antipoke_weight", 10), 10, 0, 1000),
            antipoke_max_times=_clamp_int(cfg.get("poke_antipoke_max_times", 5), 5, 1, 20),
            face_weight=_clamp_int(cfg.get("poke_face_weight", 10), 10, 0, 1000),
            face_pool=_parse_face_pool(cfg.get("poke_face_pool", list(DEFAULT_FACE_POOL))),
            face_max_copy_count=_clamp_int(cfg.get("poke_face_max_copy_count", 3), 3, 1, 10),
            llm_weight=_clamp_int(cfg.get("poke_llm_weight", 10), 10, 0, 1000),
            max_times=_clamp_int(cfg.get("poke_max_times", 5), 5, 1, 20),
            interval=_clamp_float(cfg.get("poke_interval", 0.5), 0.5, 0.0, 5.0),
        )


class PokeCooldown:
    """按用户与群聊双维度限频，防止戳一戳刷屏。"""

    def __init__(self, clock: Callable[[], float] = time.monotonic, max_entries: int = 2048):
        self.clock = clock
        self.max_entries = max(64, int(max_entries))
        self._user_last: OrderedDict[tuple[str, str], float] = OrderedDict()
        self._group_last: OrderedDict[str, float] = OrderedDict()

    def allow(
        self,
        group_id: str | int | None,
        user_id: str | int | None,
        settings: PokeGameplaySettings,
    ) -> bool:
        now = self.clock()
        gkey = str(group_id).strip() if group_id not in (None, "", 0, "0") else ""
        ukey = str(user_id).strip() if user_id not in (None, "", 0, "0") else ""
        scope_group = gkey or "private"

        if ukey and settings.user_cooldown > 0:
            last_user = self._user_last.get((scope_group, ukey))
            if last_user is not None and (now - last_user) < settings.user_cooldown:
                return False

        if gkey and settings.group_cooldown > 0:
            last_group = self._group_last.get(gkey)
            if last_group is not None and (now - last_group) < settings.group_cooldown:
                return False

        if ukey:
            self._user_last[(scope_group, ukey)] = now
            self._user_last.move_to_end((scope_group, ukey))
            while len(self._user_last) > self.max_entries:
                self._user_last.popitem(last=False)

        if gkey:
            self._group_last[gkey] = now
            self._group_last.move_to_end(gkey)
            while len(self._group_last) > self.max_entries:
                self._group_last.popitem(last=False)

        return True

    def clear(self) -> None:
        self._user_last.clear()
        self._group_last.clear()


def extract_raw_poke(event: Any) -> dict[str, Any] | None:
    """从 AstrMessageEvent 的 raw_message 解析 OneBot 戳一戳通知。"""
    msg_obj = getattr(event, "message_obj", None)
    raw = getattr(msg_obj, "raw_message", None) if msg_obj is not None else None
    if not isinstance(raw, Mapping):
        return None
    if (
        raw.get("post_type") != "notice"
        or raw.get("notice_type") != "notify"
        or raw.get("sub_type") != "poke"
    ):
        return None

    self_id = str(raw.get("self_id") or "").strip()
    user_id = str(raw.get("user_id") or "").strip()
    target_id = str(raw.get("target_id") or "").strip()
    raw_gid = raw.get("group_id")
    group_id = str(raw_gid).strip() if raw_gid not in (None, "", 0, "0") else None

    if not user_id or not target_id:
        return None

    return {
        "self_id": self_id,
        "user_id": user_id,
        "target_id": target_id,
        "group_id": group_id,
        "is_self_send": bool(self_id and user_id == self_id),
        "is_self_poked": bool(self_id and target_id == self_id),
        "is_private": group_id is None,
    }


def pick_reaction(settings: PokeGameplaySettings, rng: random.Random | None = None) -> str:
    """按权重抽取被戳时的响应方式：antipoke / face / llm。"""
    if not settings.enabled:
        return "llm"
    choices: list[str] = []
    weights: list[int] = []
    if settings.antipoke_weight > 0:
        choices.append("antipoke")
        weights.append(settings.antipoke_weight)
    if settings.face_weight > 0 and settings.face_pool:
        choices.append("face")
        weights.append(settings.face_weight)
    if settings.llm_weight > 0:
        choices.append("llm")
        weights.append(settings.llm_weight)
    if not choices:
        return "llm"
    picker = rng if rng is not None else random
    return picker.choices(choices, weights=weights, k=1)[0]


def pick_antipoke_times(settings: PokeGameplaySettings, rng: random.Random | None = None) -> int:
    picker = rng if rng is not None else random
    return picker.randint(1, max(1, settings.antipoke_max_times))


def pick_face_ids(settings: PokeGameplaySettings, rng: random.Random | None = None) -> list[int]:
    if not settings.face_pool:
        return []
    picker = rng if rng is not None else random
    face_id = picker.choice(settings.face_pool)
    count = picker.randint(1, max(1, settings.face_max_copy_count))
    return [face_id] * count


def normalize_poke_times(times: Any, max_times: int) -> int:
    return _clamp_int(times, 1, 1, max(1, int(max_times)))


def normalize_numeric_id(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    text = str(value).strip()
    if not text or not text.isdigit():
        return None
    parsed = int(text)
    return parsed if parsed > 0 else None


async def send_poke_action(
    client: Any,
    user_id: int | str,
    group_id: int | str | None = None,
) -> None:
    """兼容 aiocqhttp / NapCat 的单次戳一戳调用，优先 group_poke/friend_poke，失败时回退 send_poke。"""
    uid = normalize_numeric_id(user_id)
    if uid is None:
        raise ValueError("user_id 必须是正整数 QQ 号")
    gid = normalize_numeric_id(group_id)

    if gid is not None:
        group_poke = getattr(client, "group_poke", None)
        if callable(group_poke):
            try:
                await group_poke(group_id=gid, user_id=uid)
                return
            except Exception as first_err:
                api = getattr(client, "api", None)
                call_action = getattr(api, "call_action", None) or getattr(client, "call_action", None)
                if not callable(call_action):
                    raise first_err
                await call_action("send_poke", group_id=gid, user_id=uid)
                return
        api = getattr(client, "api", None)
        call_action = getattr(api, "call_action", None) or getattr(client, "call_action", None)
        if callable(call_action):
            await call_action("send_poke", group_id=gid, user_id=uid)
            return
        raise RuntimeError("当前 OneBot 客户端不支持群聊戳一戳接口")

    friend_poke = getattr(client, "friend_poke", None)
    if callable(friend_poke):
        try:
            await friend_poke(user_id=uid)
            return
        except Exception as first_err:
            api = getattr(client, "api", None)
            call_action = getattr(api, "call_action", None) or getattr(client, "call_action", None)
            if not callable(call_action):
                raise first_err
            await call_action("send_poke", user_id=uid)
            return
    api = getattr(client, "api", None)
    call_action = getattr(api, "call_action", None) or getattr(client, "call_action", None)
    if callable(call_action):
        await call_action("send_poke", user_id=uid)
        return
    raise RuntimeError("当前 OneBot 客户端不支持私聊戳一戳接口")


async def send_poke_burst(
    client: Any,
    target_ids: Sequence[str | int],
    *,
    group_id: str | int | None = None,
    times: int = 1,
    interval: float = 0.5,
    max_times: int = 5,
    sleep_fn: Callable[[float], Awaitable[Any]] = asyncio.sleep,
    cancel_event: asyncio.Event | None = None,
    progress_cb: Callable[[int, int], None] | None = None,
) -> int:
    """按次数和间隔依次发送戳一戳，支持毫秒级即时截停，返回实际成功发送次数。"""
    clean_targets = [tid for tid in target_ids if normalize_numeric_id(tid) is not None]
    if not clean_targets:
        return 0
    actual_times = normalize_poke_times(times, max_times)
    total_ops = len(clean_targets) * actual_times
    sent = 0
    op_index = 0
    for tid in clean_targets:
        for _ in range(actual_times):
            if cancel_event is not None and cancel_event.is_set():
                return sent
            op_index += 1
            try:
                await send_poke_action(client, tid, group_id=group_id)
                sent += 1
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning(f"[戳一戳玩法] 戳一戳失败 user_id={tid}: {exc}")
            if progress_cb is not None:
                try:
                    progress_cb(sent, total_ops)
                except Exception:
                    pass
            if op_index < total_ops and interval > 0:
                if cancel_event is not None:
                    try:
                        await asyncio.wait_for(cancel_event.wait(), timeout=interval)
                        return sent
                    except asyncio.TimeoutError:
                        pass
                else:
                    await sleep_fn(interval)
    return sent


class GroupPokeTaskManager:
    """管理群聊全员戳后台任务：单群互斥、防风控冷却、支持 /停戳 与闭嘴/休眠实时截停。"""

    def __init__(self, cooldown_seconds: float = 60.0, clock: Callable[[], float] = time.monotonic):
        self.cooldown_seconds = max(0.0, float(cooldown_seconds))
        self.clock = clock
        self._active: dict[str, dict[str, Any]] = {}
        self._last_finished: dict[str, float] = {}

    def status(self, group_id: str | int) -> tuple[bool, int, int]:
        gkey = str(group_id).strip()
        entry = self._active.get(gkey)
        if not entry or entry["task"].done():
            return False, 0, 0
        return True, int(entry["sent"]), int(entry["total"])

    def start(
        self,
        group_id: str | int,
        client: Any,
        target_ids: Sequence[str | int],
        *,
        times: int = 1,
        interval: float = 0.5,
        max_times: int = 1,
        bypass_cooldown: bool = False,
    ) -> tuple[str, int, int]:
        gkey = str(group_id).strip()
        running, cur_sent, cur_total = self.status(gkey)
        if running:
            return "busy", cur_sent, cur_total

        now = self.clock()
        if not bypass_cooldown and self.cooldown_seconds > 0:
            last = self._last_finished.get(gkey)
            if last is not None and (now - last) < self.cooldown_seconds:
                rem = max(1, math.ceil(self.cooldown_seconds - (now - last)))
                return "cooldown", rem, 0

        clean_targets = [tid for tid in target_ids if normalize_numeric_id(tid) is not None]
        if not clean_targets:
            return "empty", 0, 0

        actual_times = normalize_poke_times(times, max_times)
        total = len(clean_targets) * actual_times
        cancel_ev = asyncio.Event()
        state: dict[str, Any] = {
            "cancel_event": cancel_ev,
            "sent": 0,
            "total": total,
            "task": None,
        }

        def _on_progress(sent_n: int, total_n: int) -> None:
            state["sent"] = sent_n
            state["total"] = total_n

        async def _runner() -> None:
            try:
                await send_poke_burst(
                    client,
                    clean_targets,
                    group_id=gkey,
                    times=actual_times,
                    interval=interval,
                    max_times=max_times,
                    cancel_event=cancel_ev,
                    progress_cb=_on_progress,
                )
            except asyncio.CancelledError:
                pass
            except Exception as exc:
                logger.warning(f"[戳一戳玩法] 群全员戳任务异常 group={gkey}: {exc}")
            finally:
                self._last_finished[gkey] = self.clock()
                if self._active.get(gkey) is state:
                    self._active.pop(gkey, None)

        task = asyncio.create_task(_runner(), name=f"hub-poke-all-{gkey}")
        state["task"] = task
        self._active[gkey] = state
        return "started", 0, total

    def cancel(self, group_id: str | int) -> tuple[bool, int, int]:
        gkey = str(group_id).strip()
        entry = self._active.get(gkey)
        if not entry:
            return False, 0, 0
        sent = int(entry["sent"])
        total = int(entry["total"])
        entry["cancel_event"].set()
        task = entry.get("task")
        if task is not None and not task.done():
            task.cancel()
        self._active.pop(gkey, None)
        self._last_finished[gkey] = self.clock()
        return True, sent, total

    def cancel_all(self) -> int:
        count = 0
        for gkey in list(self._active.keys()):
            stopped, _, _ = self.cancel(gkey)
            if stopped:
                count += 1
        return count


def extract_at_ids(
    messages: Sequence[Any],
    message_str: str,
    *,
    self_id: str = "",
    skip_first_seg: bool = True,
) -> list[str]:
    """提取消息中被 @ 的 QQ 号列表（去重、排除机器人自己）。"""
    segs = list(messages)[1:] if skip_first_seg and len(messages) > 1 else list(messages)
    seen: list[str] = []
    seen_set: set[str] = set()

    def _add(val: Any) -> None:
        s = str(val or "").strip()
        if s.isdigit() and s != self_id and s not in seen_set:
            seen_set.add(s)
            seen.append(s)

    for seg in segs:
        if type(seg).__name__ == "At" and hasattr(seg, "qq"):
            _add(getattr(seg, "qq"))
    for token in (message_str or "").split():
        if token.startswith("@") and token[1:].isdigit():
            _add(token[1:])
    return seen


def parse_poke_cmd_times(message_str: str, max_times: int) -> int:
    tokens = (message_str or "").strip().split()
    if tokens and tokens[-1].isdigit():
        return normalize_poke_times(tokens[-1], max_times)
    return 1


async def resolve_poke_cmd_targets(
    *,
    message_str: str,
    messages: Sequence[Any],
    sender_id: str,
    self_id: str,
    group_id: str | None,
    is_admin: bool,
    fetch_group_members: Callable[[], Awaitable[Sequence[str | int]]] | None = None,
    fetch_group_history: Callable[[], Awaitable[Sequence[Mapping[str, Any]]]] | None = None,
) -> list[str]:
    """解析 /戳、/戳我、/戳全体成员 的目标 QQ 列表（安全支持群聊和私聊）。"""
    msg = (message_str or "").strip()
    self_s = str(self_id or "").strip()
    sender_s = str(sender_id or "").strip()
    gid_s = str(group_id or "").strip()

    target_ids: list[str] = extract_at_ids(messages, msg, self_id=self_s)
    if "我" in msg and sender_s.isdigit():
        target_ids.append(sender_s)
    if "全体成员" in msg and is_admin and gid_s and fetch_group_members is not None:
        members = await fetch_group_members()
        target_ids = [str(mid).strip() for mid in members if str(mid).strip().isdigit()]
    if not target_ids:
        if gid_s and fetch_group_history is not None:
            history = await fetch_group_history()
            target_ids = list(
                dict.fromkeys(
                    str(m.get("sender", {}).get("user_id") or "").strip()
                    for m in history
                    if isinstance(m, Mapping)
                    and isinstance(m.get("sender"), Mapping)
                    and str(m["sender"].get("user_id") or "").strip().isdigit()
                    and str(m["sender"].get("user_id") or "").strip() != self_s
                )
            )
        elif not gid_s and sender_s.isdigit():
            target_ids = [sender_s]

    deduped: list[str] = []
    seen: set[str] = set()
    for tid in target_ids:
        if tid.isdigit() and tid != self_s and tid not in seen:
            seen.add(tid)
            deduped.append(tid)
    return deduped
