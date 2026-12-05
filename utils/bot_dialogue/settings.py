"""多机器人对话协调配置加载与校验（同时支持扁平旧键名与 bot_dialogue_* 前缀键名）。"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Mapping

# 旧独立插件配置键 -> 互动中枢统一配置键
BOT_DIALOGUE_KEY_MAP: dict[str, str] = {
    "enabled": "bot_dialogue_enabled",
    "peer_bot_ids": "bot_dialogue_peer_bot_ids",
    "session_whitelist": "bot_dialogue_session_whitelist",
    "enable_private": "bot_dialogue_enable_private",
    "enable_group": "bot_dialogue_enable_group",
    "aggregate_all_private": "bot_dialogue_aggregate_all_private",
    "debounce_seconds": "bot_dialogue_debounce_seconds",
    "incomplete_grace_seconds": "bot_dialogue_incomplete_grace_seconds",
    "max_wait_seconds": "bot_dialogue_max_wait_seconds",
    "max_fragments_per_turn": "bot_dialogue_max_fragments_per_turn",
    "processing_queue_timeout_seconds": "bot_dialogue_processing_queue_timeout_seconds",
    "group_pair_ttl_seconds": "bot_dialogue_group_pair_ttl_seconds",
    "group_human_interrupt_mode": "bot_dialogue_group_human_interrupt_mode",
    "bypass_gcp_in_active_dialogue": "bot_dialogue_bypass_gcp",
    "disable_segment_in_private_bot_chat": "bot_dialogue_disable_segment_in_private",
    "enable_autonomous_stop": "bot_dialogue_enable_autonomous_stop",
    "enable_loop_breaker": "bot_dialogue_enable_loop_breaker",
    "loop_break_threshold": "bot_dialogue_loop_break_threshold",
    "farewell_pingpong_limit": "bot_dialogue_farewell_pingpong_limit",
    "max_consecutive_turns": "bot_dialogue_max_consecutive_turns",
    "loop_cooldown_seconds": "bot_dialogue_loop_cooldown_seconds",
    "group_max_consecutive_turns": "bot_dialogue_group_max_consecutive_turns",
    "group_cooldown_seconds": "bot_dialogue_group_cooldown_seconds",
    "priority": "bot_dialogue_priority",
    "debug_log": "bot_dialogue_debug_log",
}


def _get(cfg: Mapping[str, Any], raw_key: str, default: Any) -> Any:
    prefixed = BOT_DIALOGUE_KEY_MAP.get(raw_key, f"bot_dialogue_{raw_key}")
    if prefixed in cfg:
        return cfg[prefixed]
    if raw_key in cfg:
        return cfg[raw_key]
    return default


def _bool(cfg: Mapping[str, Any], key: str, default: bool) -> bool:
    val = _get(cfg, key, default)
    if isinstance(val, bool):
        return val
    if isinstance(val, str):
        low = val.strip().lower()
        if low in ("true", "1", "yes", "on"):
            return True
        if low in ("false", "0", "no", "off"):
            return False
    return bool(default)


def _float(cfg: Mapping[str, Any], key: str, default: float, low: float, high: float) -> float:
    raw = _get(cfg, key, default)
    try:
        val = float(raw)
        if not math.isfinite(val):
            return default
    except (TypeError, ValueError):
        return default
    return max(low, min(high, val))


def _int(cfg: Mapping[str, Any], key: str, default: int, low: int, high: int) -> int:
    raw = _get(cfg, key, default)
    try:
        if isinstance(raw, bool):
            return default
        val = int(raw)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, val))


def _str_set(cfg: Mapping[str, Any], key: str) -> frozenset[str]:
    raw = _get(cfg, key, [])
    if isinstance(raw, str):
        items = [part.strip() for part in raw.replace("，", ",").splitlines() for part in part.split(",")]
    elif isinstance(raw, (list, tuple, set, frozenset)):
        items = [str(item).strip() for item in raw]
    else:
        items = []
    return frozenset(item for item in items if item)


@dataclass(frozen=True)
class Settings:
    enabled: bool = True
    peer_bot_ids: frozenset[str] = field(default_factory=frozenset)
    session_whitelist: frozenset[str] = field(default_factory=frozenset)
    enable_private: bool = True
    enable_group: bool = True
    aggregate_all_private: bool = False

    debounce_seconds: float = 3.2
    incomplete_grace_seconds: float = 1.2
    max_wait_seconds: float = 16.0
    max_fragments_per_turn: int = 16
    processing_queue_timeout_seconds: float = 120.0

    group_pair_ttl_seconds: float = 180.0
    group_human_interrupt_mode: str = "keep_context"
    bypass_gcp_in_active_dialogue: bool = True
    disable_segment_in_private_bot_chat: bool = True

    enable_autonomous_stop: bool = True
    enable_loop_breaker: bool = True
    loop_break_threshold: int = 3
    farewell_pingpong_limit: int = 2
    max_consecutive_turns: int = 0
    loop_cooldown_seconds: float = 1800.0
    group_max_consecutive_turns: int = 15
    group_cooldown_seconds: float = 900.0

    priority: int = 5000
    debug_log: bool = False

    @classmethod
    def from_config(cls, config: Mapping[str, Any] | None) -> "Settings":
        cfg = config if isinstance(config, Mapping) else {}
        interrupt_mode = str(_get(cfg, "group_human_interrupt_mode", "keep_context") or "keep_context").strip()
        if interrupt_mode not in ("keep_context", "pause_pair"):
            interrupt_mode = "keep_context"

        debounce = _float(cfg, "debounce_seconds", 3.2, 0.3, 20.0)
        max_wait = _float(cfg, "max_wait_seconds", 16.0, 2.0, 60.0)
        if max_wait < debounce:
            max_wait = max(debounce + 1.0, 2.0)

        return cls(
            enabled=_bool(cfg, "enabled", True),
            peer_bot_ids=_str_set(cfg, "peer_bot_ids"),
            session_whitelist=_str_set(cfg, "session_whitelist"),
            enable_private=_bool(cfg, "enable_private", True),
            enable_group=_bool(cfg, "enable_group", True),
            aggregate_all_private=_bool(cfg, "aggregate_all_private", False),
            debounce_seconds=debounce,
            incomplete_grace_seconds=_float(cfg, "incomplete_grace_seconds", 1.2, 0.0, 10.0),
            max_wait_seconds=max_wait,
            max_fragments_per_turn=_int(cfg, "max_fragments_per_turn", 16, 2, 50),
            processing_queue_timeout_seconds=_float(cfg, "processing_queue_timeout_seconds", 120.0, 10.0, 600.0),
            group_pair_ttl_seconds=_float(cfg, "group_pair_ttl_seconds", 180.0, 15.0, 3600.0),
            group_human_interrupt_mode=interrupt_mode,
            bypass_gcp_in_active_dialogue=_bool(cfg, "bypass_gcp_in_active_dialogue", True),
            disable_segment_in_private_bot_chat=_bool(cfg, "disable_segment_in_private_bot_chat", True),
            enable_autonomous_stop=_bool(cfg, "enable_autonomous_stop", True),
            enable_loop_breaker=_bool(cfg, "enable_loop_breaker", True),
            loop_break_threshold=_int(cfg, "loop_break_threshold", 3, 2, 10),
            farewell_pingpong_limit=_int(cfg, "farewell_pingpong_limit", 2, 1, 10),
            max_consecutive_turns=_int(cfg, "max_consecutive_turns", 0, 0, 500),
            loop_cooldown_seconds=_float(cfg, "loop_cooldown_seconds", 1800.0, 10.0, 7200.0),
            group_max_consecutive_turns=_int(cfg, "group_max_consecutive_turns", 15, 0, 500),
            group_cooldown_seconds=_float(cfg, "group_cooldown_seconds", 900.0, 10.0, 7200.0),
            priority=_int(cfg, "priority", 5000, 0, 1000000),
            debug_log=_bool(cfg, "debug_log", False),
        )

    def is_peer_bot(self, sender_id: str, umo: str = "", is_private: bool = False) -> bool:
        sid = str(sender_id or "").strip()
        if sid and sid in self.peer_bot_ids:
            return True
        if is_private and umo and umo in self.session_whitelist:
            return True
        return False

    def should_aggregate_private(self, sender_id: str, umo: str) -> bool:
        if not self.enable_private:
            return False
        if self.aggregate_all_private:
            return True
        return self.is_peer_bot(sender_id, umo=umo, is_private=True)
