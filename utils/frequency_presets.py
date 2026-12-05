"""互动中枢互动频度 4 档快捷预设（供 Web 设置页与 /互动 频度 指令共用）。"""
from __future__ import annotations

import math
from typing import Any, Mapping

FREQUENCY_PRESETS: tuple[dict[str, Any], ...] = (
    {
        "id": "silent",
        "label": "潜水静默",
        "short": "潜水",
        "aliases": ("潜水", "潜水静默", "静默", "低", "1", "silent"),
        "summary": "关闭群冷场主动说话，基本只在被 @、叫唤醒词或被戳时开口，极省额度。",
        "stats": "插话 0.5% · 接话 10% · 关冷场主动",
        "values": {
            "enable_proactive_chat": False,
            "initial_probability": 0.005,
            "after_reply_probability": 0.10,
            "attention_increased_probability": 0.15,
            "proactive_probability": 0.01,
            "proactive_cooldown_duration": 3600,
            "reply_density_max_replies": 2,
            "poke_follow_probability": 0.03,
            "poke_after_reply_probability": 0.05,
        },
    },
    {
        "id": "quiet",
        "label": "安静克制",
        "short": "安静",
        "aliases": ("安静", "安静克制", "克制", "偏低", "2", "quiet"),
        "summary": "偶尔自然插话、不抢话，冷场很少主动冒泡（日常推荐基准）。",
        "stats": "插话 2% · 接话 30% · 主动 2%",
        "values": {
            "enable_proactive_chat": True,
            "initial_probability": 0.02,
            "after_reply_probability": 0.30,
            "attention_increased_probability": 0.45,
            "proactive_probability": 0.02,
            "proactive_cooldown_duration": 1800,
            "reply_density_max_replies": 3,
            "poke_follow_probability": 0.10,
            "poke_after_reply_probability": 0.15,
        },
    },
    {
        "id": "active",
        "label": "自然活跃",
        "short": "活跃",
        "aliases": ("活跃", "自然活跃", "自然", "偏高", "3", "active"),
        "summary": "聊起来接梗顺畅，冷场适度暖场，保持舒服的群聊活人感。",
        "stats": "插话 6% · 接话 55% · 主动 8%",
        "values": {
            "enable_proactive_chat": True,
            "initial_probability": 0.06,
            "after_reply_probability": 0.55,
            "attention_increased_probability": 0.60,
            "proactive_probability": 0.08,
            "proactive_cooldown_duration": 1200,
            "reply_density_max_replies": 5,
            "poke_follow_probability": 0.15,
            "poke_after_reply_probability": 0.25,
        },
    },
    {
        "id": "lively",
        "label": "话痨热场",
        "short": "话痨",
        "aliases": ("话痨", "话痨热场", "热场", "高", "4", "lively"),
        "summary": "群聊氛围组高频互动（仍受双机防接龙上限与发言管道分段护栏约束）。",
        "stats": "插话 15% · 接话 80% · 主动 20%",
        "values": {
            "enable_proactive_chat": True,
            "initial_probability": 0.15,
            "after_reply_probability": 0.80,
            "attention_increased_probability": 0.75,
            "proactive_probability": 0.20,
            "proactive_cooldown_duration": 600,
            "reply_density_max_replies": 8,
            "poke_follow_probability": 0.25,
            "poke_after_reply_probability": 0.35,
        },
    },
)


def _same_value(actual: Any, expected: Any) -> bool:
    if isinstance(expected, bool):
        return type(actual) is bool and actual is expected
    if isinstance(expected, (int, float)) and not isinstance(actual, bool):
        try:
            return math.isclose(float(actual), float(expected), rel_tol=0.0, abs_tol=1e-6)
        except (TypeError, ValueError):
            return False
    return actual == expected


def find_frequency_preset(query: str) -> dict[str, Any] | None:
    token = str(query or "").strip().lower()
    if not token:
        return None
    for preset in FREQUENCY_PRESETS:
        if token == preset["id"].lower() or token in (a.lower() for a in preset["aliases"]):
            return preset
    return None


def match_frequency_preset(config: Mapping[str, Any]) -> dict[str, Any] | None:
    for preset in FREQUENCY_PRESETS:
        if all(_same_value(config.get(k), v) for k, v in preset["values"].items()):
            return preset
    return None


def public_presets() -> list[dict[str, Any]]:
    return [
        {
            "id": p["id"],
            "label": p["label"],
            "short": p["short"],
            "summary": p["summary"],
            "stats": p["stats"],
            "values": dict(p["values"]),
        }
        for p in FREQUENCY_PRESETS
    ]


def format_frequency_summary(config: Mapping[str, Any]) -> str:
    matched = match_frequency_preset(config)
    name = matched["label"] if matched else "自定义"
    init_p = float(config.get("initial_probability", 0.0) or 0.0) * 100
    after_p = float(config.get("after_reply_probability", 0.0) or 0.0) * 100
    attn_p = float(config.get("attention_increased_probability", 0.0) or 0.0) * 100
    proactive_on = bool(config.get("enable_proactive_chat", False))
    proactive_p = float(config.get("proactive_probability", 0.0) or 0.0) * 100
    density = int(config.get("reply_density_max_replies", 3) or 0)
    pro_str = f"冷场主动 {proactive_p:.1f}%".replace(".0%", "%") if proactive_on else "冷场主动 关闭"
    init_str = f"{init_p:.1f}%".replace(".0%", "%")
    after_str = f"{after_p:.1f}%".replace(".0%", "%")
    attn_str = f"{attn_p:.1f}%".replace(".0%", "%")
    return f"{name}（插话 {init_str}｜接话 {after_str}｜注意力 {attn_str}｜{pro_str}｜5分钟密度上限 {density}）"
