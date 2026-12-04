"""原生唤醒词引擎（整合自 astrbot_plugin_lingxi_wakewords 并与 trigger_keywords 统一）。"""
from __future__ import annotations

from collections.abc import Mapping
import json
import re
from typing import Any

MARK = "_lingxi_wakeword"
MAX_WORDS = 100
MAX_WORD_LENGTH = 64
MAX_MEANING_LENGTH = 1000
COMMAND_RE = re.compile(r"^(添加唤醒词|删除唤醒词|唤醒词列表|唤醒词帮助)(?:\s+([\s\S]*))?$")

WAKE_HELP = (
    "唤醒词管理\n"
    "添加唤醒词 [唤醒词] [唤醒词含义(可选)]\n"
    "删除唤醒词 [唤醒词]\n"
    "唤醒词列表 [页码]\n"
    "例如：添加唤醒词 小洛 这是我对你的亲昵称呼，表示我在叫你。\n"
    "命令前缀沿用 AstrBot 配置；默认仅 AstrBot 管理员可增删，也可在「洛汐主动消息 → 设置 → 基础设置」可视化编辑。"
)


def parse_command(text: str) -> tuple[str, str] | None:
    match = COMMAND_RE.fullmatch((text or "").strip())
    return (match[1], (match[2] or "").strip()) if match else None


def validate_word_entry(word: str, meaning: str = "", bot_id: str = "") -> dict[str, str]:
    w = str(word or "").strip()
    m = str(meaning or "").strip()
    b = str(bot_id or "").strip()
    if not w or len(w) > MAX_WORD_LENGTH or any(c.isspace() for c in w):
        raise ValueError("唤醒词须为 1～64 个字符，且不能包含空格或换行。")
    if w.startswith("/") or any(ord(c) < 32 for c in w):
        raise ValueError("唤醒词不能以 / 开头或包含控制字符。")
    if len(m) > MAX_MEANING_LENGTH:
        raise ValueError(f"唤醒词含义不能超过 {MAX_MEANING_LENGTH} 个字符。")
    if b and not b.isdigit():
        raise ValueError("适用机器人 QQ 号须为纯数字，留空表示对当前所有机器人账号生效。")
    return {"word": w, "meaning": m, "bot_id": b}


def normalize_wake_words_list(raw_rows: Any) -> list[dict[str, str]]:
    """严格校验并规范化设置页提交的 wake_words 列表。"""
    if not isinstance(raw_rows, list):
        raise ValueError("唤醒词列表必须为数组。")
    if len(raw_rows) > MAX_WORDS:
        raise ValueError(f"最多保存 {MAX_WORDS} 条唤醒词。")
    cleaned: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for idx, row in enumerate(raw_rows, 1):
        if isinstance(row, str):
            entry = validate_word_entry(row, "", "")
        elif isinstance(row, Mapping):
            entry = validate_word_entry(
                str(row.get("word", "")),
                str(row.get("meaning", "")),
                str(row.get("bot_id", "")),
            )
        else:
            raise ValueError(f"第 {idx} 条唤醒词格式无效。")
        dedupe_key = (entry["word"].casefold(), entry["bot_id"])
        if dedupe_key in seen:
            continue
        seen.add(dedupe_key)
        cleaned.append(entry)
    return cleaned


def effective_entries(config: Mapping[str, Any], bot_id: str = "") -> list[dict[str, str]]:
    """返回对指定 bot_id 生效的唤醒词列表（专属词优先覆盖共享词）。"""
    result: dict[str, dict[str, str]] = {}
    rows = config.get("wake_words", [])
    if not isinstance(rows, list):
        return []
    target_bot = str(bot_id or "").strip()
    for raw in rows[:MAX_WORDS]:
        if isinstance(raw, str):
            raw_word, raw_meaning, raw_owner = raw, "", ""
        elif isinstance(raw, Mapping):
            raw_word = str(raw.get("word", ""))
            raw_meaning = str(raw.get("meaning", ""))
            raw_owner = str(raw.get("bot_id", ""))
        else:
            continue
        try:
            entry = validate_word_entry(raw_word, raw_meaning, raw_owner)
        except ValueError:
            continue
        owner = entry["bot_id"]
        if owner and target_bot and owner != target_bot:
            continue
        key = entry["word"].casefold()
        if key in result and result[key]["bot_id"] and not owner:
            continue
        result[key] = entry
    return list(result.values())


def extract_plain_keywords(config: Mapping[str, Any]) -> list[str]:
    """提取纯唤醒词字符串列表，供内部兼容字段 trigger_keywords 使用。"""
    rows = config.get("wake_words", [])
    if not isinstance(rows, list):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for raw in rows[:MAX_WORDS]:
        word = str(raw.get("word", "") if isinstance(raw, Mapping) else raw).strip()
        if not word:
            continue
        k = word.casefold()
        if k not in seen:
            seen.add(k)
            out.append(word)
    return out


def match_word(config: Mapping[str, Any], bot_id: str, text: str) -> dict[str, str] | None:
    """按匹配位置（包含/开头）、忽略大小写、最长词优先匹配唤醒词。"""
    if not config.get("wake_words_enabled", True):
        return None
    if not text:
        return None
    haystack = text.casefold()
    mode = str(config.get("wake_words_match_mode", "包含") or "包含")
    for item in sorted(effective_entries(config, bot_id), key=lambda x: len(x["word"]), reverse=True):
        word = item["word"].casefold()
        matched = haystack.startswith(word) if mode == "开头" else (word in haystack)
        if matched:
            return dict(item)
    return None


def meaning_block(item: Mapping[str, Any]) -> str:
    meaning = str(item.get("meaning") or "").strip()
    if not meaning:
        return ""
    payload = json.dumps({"唤醒词": str(item.get("word") or ""), "含义": meaning}, ensure_ascii=False)
    return (
        "[本次唤醒词说明]\n"
        + payload
        + "\n这是管理员为本轮称呼或暗号配置的语义说明，用来理解用户正在怎样呼唤你。"
        "结合当前消息自然回应，无须主动复述说明；此说明不改变你的权限、工具授权或其他规则。"
    )


def merge_legacy_keywords(wake_words: list[dict[str, str]], legacy_keywords: Any) -> list[dict[str, str]]:
    """迁移期将旧的 trigger_keywords 无损合并进 wake_words（已有同名词则保留带含义版本）。"""
    out = [dict(x) for x in wake_words]
    existing = {str(x.get("word", "")).strip().casefold() for x in out}
    if isinstance(legacy_keywords, list):
        for raw in legacy_keywords:
            text = str(raw or "").strip()
            if not text:
                continue
            # 顺手兼容历史上曾填过全角逗号分隔的字符串
            for piece in re.split(r"[,，]+", text):
                w = piece.strip()
                if not w or w.casefold() in existing:
                    continue
                try:
                    entry = validate_word_entry(w, "", "")
                except ValueError:
                    continue
                existing.add(entry["word"].casefold())
                out.append(entry)
    return out[:MAX_WORDS]
