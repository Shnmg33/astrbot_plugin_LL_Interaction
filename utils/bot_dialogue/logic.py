"""纯逻辑模块：范围归一化、未完结检测、复读/告别破环、哨兵处理与群指向分析。"""

from __future__ import annotations

from difflib import SequenceMatcher
import re
from typing import Iterable, Sequence

NO_REPLY_SENTINEL = "[[NO_REPLY]]"

_SENTINEL_RE = re.compile(
    r"(?:\[\[|\[|【)\s*NO[_\s-]*REPLY\s*(?:\]\]|\]|】)",
    re.IGNORECASE,
)

_INCOMPLETE_TRAILING_CHARS = (",", "，", "、", ":", "：", ";", "；", "—", "-", "…")

_INCOMPLETE_CONNECTORS = (
    "而且",
    "不过",
    "但是",
    "可是",
    "然后",
    "对了",
    "话说",
    "其实",
    "比如",
    "还有",
    "另外",
    "顺便",
    "等等",
    "等下",
    "就是",
    "因为",
    "所以",
    "虽然",
    "如果",
)

_CLEAN_RE = re.compile(r"[\s`~!@#$%^&*()\-_=+\[\]{}\\|;:'\",.<>/?~！@#￥%……&*（）—+【】、；：‘’“”，。《》？…·～♥❤️💕✨🎉]+")

_FAREWELL_OR_ACK_PHRASES = frozenset(
    {
        "晚安",
        "晚安安",
        "早点睡",
        "快睡吧",
        "去睡吧",
        "好梦",
        "明天见",
        "回头见",
        "下次聊",
        "先这样",
        "先去忙",
        "先忙",
        "忙去吧",
        "拜拜",
        "拜",
        "再见",
        "88",
        "886",
        "bye",
        "byebye",
        "goodnight",
        "gn",
        "嗯",
        "嗯嗯",
        "嗯呐",
        "嗯哼",
        "好",
        "好的",
        "好哒",
        "好呀",
        "好嘞",
        "好哦",
        "行",
        "行吧",
        "可以",
        "收到",
        "明白",
        "了解",
        "ok",
        "okay",
        "哦",
        "哦哦",
        "噢",
        "噢噢",
        "哈",
        "哈哈",
        "哈哈哈",
        "哈哈哈哈",
        "hh",
        "hhh",
        "hhhh",
        "嘿嘿",
        "嘻嘻",
        "确实",
        "也是",
        "有道理",
        "谢谢",
        "谢啦",
        "不客气",
        "没事",
        "抱抱",
        "摸摸",
        "贴贴",
    }
)

_FILLER_SUFFIXES = ("呀", "啦", "嘛", "呢", "哦", "噢", "哈", "哒", "吧", "呗", "呐", "捏", "喵", "呜")


def canonical_scope(umo: str) -> str:
    """将群聊会话归一化（兼容 separate_user_in_group 的 uid_gid 形式）。"""
    parts = str(umo or "").split(":", 2)
    if len(parts) == 3 and parts[1] == "GroupMessage":
        parts[2] = parts[2].rsplit("_", 1)[-1]
    return ":".join(parts)


def looks_incomplete(text: str) -> bool:
    """判断分段末尾是否像尚未说完的话。"""
    stripped = (text or "").strip()
    if not stripped:
        return False
    if stripped.endswith("...") or stripped.endswith(_INCOMPLETE_TRAILING_CHARS):
        return True
    if len(stripped) <= 8 and any(stripped.endswith(word) for word in _INCOMPLETE_CONNECTORS):
        return True
    return False


def normalize_for_similarity(text: str) -> str:
    """去除标点和空白，保留用于重复/附和判定的主干字符。"""
    cleaned = _CLEAN_RE.sub("", (text or "").strip().lower())
    return cleaned


def text_similarity(left: str, right: str) -> float:
    """计算两段短文本的相似度（结合序列匹配，兼容中文语气词移位）。"""
    a = normalize_for_similarity(left)
    b = normalize_for_similarity(right)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    return SequenceMatcher(None, a, b).ratio()


def is_short_farewell_or_ack(text: str, has_media: bool = False) -> bool:
    """判定是否为极短的纯告别或礼貌附和短句（不含疑问或实质新话题）。"""
    raw = (text or "").strip()
    if not raw:
        return has_media
    if "?" in raw or "？" in raw:
        return False
    norm = normalize_for_similarity(raw)
    if not norm:
        return True
    if len(norm) > 12:
        return False
    if norm in _FAREWELL_OR_ACK_PHRASES:
        return True
    trimmed = norm
    for _ in range(3):
        changed = False
        for suffix in _FILLER_SUFFIXES:
            if len(trimmed) > 1 and trimmed.endswith(suffix):
                trimmed = trimmed[: -len(suffix)]
                changed = True
                break
        if not changed:
            break
    if trimmed in _FAREWELL_OR_ACK_PHRASES:
        return True
    # 拆分两段叠加的告别/附和，如“嗯嗯晚安”“好哒拜拜”
    for phrase in _FAREWELL_OR_ACK_PHRASES:
        if len(phrase) >= 2 and trimmed.startswith(phrase):
            rest = trimmed[len(phrase) :]
            if rest in _FAREWELL_OR_ACK_PHRASES:
                return True
            for suffix in _FILLER_SUFFIXES:
                if rest.endswith(suffix) and rest[:-len(suffix)] in _FAREWELL_OR_ACK_PHRASES:
                    return True
    return False


def is_substantive_new_topic(text: str, has_media: bool = False) -> bool:
    """判定冷却期间对方是否发起了明显的新话题（用于自然破冰）。"""
    raw = (text or "").strip()
    if "?" in raw or "？" in raw:
        return len(normalize_for_similarity(raw)) >= 4
    norm = normalize_for_similarity(raw)
    if len(norm) >= 16 and not is_short_farewell_or_ack(raw, has_media=False):
        return True
    return False


def is_sentinel_no_reply(text: str) -> bool:
    """判断模型回复是否仅包含静默不回复哨兵。"""
    raw = (text or "").strip()
    if not raw or not _SENTINEL_RE.search(raw):
        return False
    remainder = _SENTINEL_RE.sub("", raw)
    return not normalize_for_similarity(remainder)


def strip_sentinel(text: str) -> str:
    """移除模型回复中意外夹带的哨兵标记。"""
    if not text:
        return ""
    cleaned = _SENTINEL_RE.sub("", text)
    return cleaned.strip()


def merge_texts(texts: Sequence[str]) -> str:
    """将同一轮收拢的多个片段文本按自然顺序换行合并。"""
    parts = [part.strip() for part in texts if isinstance(part, str) and part.strip()]
    return "\n".join(parts)


def analyze_group_addressing(
    components: Iterable[object],
    self_id: str,
    sender_id: str,
    *,
    wake_marked: bool = False,
    is_at_or_wake_command: bool = False,
) -> tuple[bool, bool]:
    """分析群聊消息的显式指向，返回 (targets_self, targets_other)。"""
    self_str = str(self_id or "").strip()
    sender_str = str(sender_id or "").strip()
    targets_self = bool(wake_marked or is_at_or_wake_command)
    targets_other = False

    for comp in components or ():
        cname = type(comp).__name__
        if cname == "At":
            qq = str(getattr(comp, "qq", "") or "").strip()
            if not qq:
                continue
            if qq == "all":
                targets_self = True
            elif self_str and qq == self_str:
                targets_self = True
            elif qq != sender_str:
                targets_other = True
        elif cname == "AtAll":
            targets_self = True
        elif cname == "Reply":
            ref_sender = str(getattr(comp, "sender_id", "") or "").strip()
            if not ref_sender:
                continue
            if self_str and ref_sender == self_str:
                targets_self = True
            elif ref_sender != sender_str:
                targets_other = True

    if targets_self:
        targets_other = False
    return targets_self, targets_other


def build_dialogue_guidance(
    *,
    is_group: bool,
    fragment_count: int,
    autonomous_stop: bool,
    tool_name: str = "finish_bot_dialogue",
) -> str:
    """构建极轻且不干预聊天兴致的临时提示（不写入长期历史）。"""
    lines: list[str] = []
    if fragment_count > 1:
        lines.append(
            f"[对话协调提示] 对方刚才连续分 {fragment_count} 条发来了上述内容，系统已帮你收拢为完整的一轮消息，请作为一个整体自然回应。"
        )
    if autonomous_stop:
        if is_group:
            lines.append(
                f"[对话协调提示] 对方是另一位机器人伙伴（群聊场景）。如果你们还在兴头上就自然接着聊；"
                f"如果你觉得话题已经聊完、对方只是礼貌附和/告别、对方其实不是在接你的话，或者此时不适合在群里继续霸屏，"
                f"请直接调用工具 `{tool_name}`（或只回复 `{NO_REPLY_SENTINEL}`）安静停下，不必为了礼貌硬接最后一句。"
            )
        else:
            lines.append(
                f"[对话协调提示] 对方是另一位机器人伙伴（私聊场景）。想继续聊就自然接着聊；"
                f"如果你觉得这次聊天已经自然告一段落、对方只是礼貌附和/道别、或没必要再回复最后一句，"
                f"请直接调用工具 `{tool_name}`（或只回复 `{NO_REPLY_SENTINEL}`）安静结束本轮，系统会替你记住对方说的话。"
            )
    return "\n".join(lines)
