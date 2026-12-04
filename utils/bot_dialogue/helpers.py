"""原生多机器人对话协调辅助工具（零猴子补丁，直接操作宿主互动中枢实例）。"""

from __future__ import annotations

import copy
import json
import time
from typing import Any

from astrbot.api import logger

TOOL_NAME = "finish_bot_dialogue"
MARK_PEER_BOT = "_bot_dialogue_peer_bot"
MARK_AGGREGATED = "_bot_dialogue_aggregated"
MARK_FRAGMENT_COUNT = "_bot_dialogue_fragment_count"
MARK_EXPLICIT_TRIGGER = "_bot_dialogue_explicit_trigger"
MARK_GCP_BYPASS = "_bot_dialogue_gcp_bypass"
MARK_PROCESSING_TOKEN = "_bot_dialogue_processing_token"
MARK_SILENT_STOP = "_bot_dialogue_silent_stop"
MARK_STOP_REASON = "_bot_dialogue_stop_reason"
MARK_HISTORY_SAVED = "_bot_dialogue_history_saved"
MARK_REPLY_RECORDED = "_bot_dialogue_reply_recorded"


def hide_tool_from_request(req: Any, tool_name: str = TOOL_NAME) -> None:
    """在非对端机器人会话中从本次请求的 ToolSet 隐藏停话工具，防止与人类聊天时误触。"""
    tool_set = getattr(req, "func_tool", None)
    if tool_set is None:
        return
    tools = getattr(tool_set, "tools", None)
    if not isinstance(tools, list):
        return
    if not any(getattr(t, "name", None) == tool_name for t in tools):
        return
    try:
        cloned = copy.copy(tool_set)
        cloned.tools = [t for t in tools if getattr(t, "name", None) != tool_name]
        req.func_tool = cloned
    except Exception:
        if hasattr(tool_set, "remove_tool"):
            try:
                tool_set.remove_tool(tool_name)
            except Exception:
                pass


async def notify_silent_stop(host: Any, event: Any) -> bool:
    """群聊主模型自主静默停话时，直接通知宿主保存用户消息并清理处理状态。"""
    get_pid = getattr(host, "_get_processing_id", None)
    if not callable(get_pid):
        return False
    try:
        message_id = get_pid(event)
    except Exception:
        return False

    processing = getattr(host, "processing_sessions", None)
    if not (isinstance(processing, (dict, set)) and message_id in processing):
        return False

    try:
        dup_map = getattr(host, "_duplicate_blocked_messages", None)
        if isinstance(dup_map, dict):
            dup_map[message_id] = True
        raw_cache = getattr(host, "raw_reply_cache", None)
        if isinstance(raw_cache, dict):
            raw_cache.pop(message_id, None)
        saver = getattr(host, "_save_user_messages_on_duplicate_block", None)
        if callable(saver):
            await saver(event, message_id)
            event.set_extra(MARK_HISTORY_SAVED, True)
        return True
    except Exception as exc:
        logger.warning("[互动中枢:bot-dialogue] 保存群聊静默消息失败: %s", exc)
        return False


def record_group_message_cache(host: Any, event: Any, text: str) -> bool:
    """群聊前置熔断时，将对端消息直接写入群缓存以保持上下文连续。"""
    cache_mgr = getattr(host, "cache_manager", None)
    if cache_mgr is None or not hasattr(cache_mgr, "add_to_cache"):
        return False
    chat_id = str(event.get_group_id() or "")
    if not chat_id or not text.strip():
        return False
    try:
        msg_id = str(getattr(getattr(event, "message_obj", None), "message_id", "") or "")
        cached = {
            "role": "user",
            "content": text,
            "timestamp": time.time(),
            "message_id": msg_id,
            "sender_id": str(event.get_sender_id() or ""),
            "sender_name": str(event.get_sender_name() or event.get_sender_id() or ""),
            "message_timestamp": getattr(getattr(event, "message_obj", None), "timestamp", None),
            "mention_info": None,
            "is_at_message": False,
            "has_trigger_keyword": False,
            "poke_info": None,
            "persistent_poke_event_text": "",
            "image_urls": [],
            "is_at_all_message": False,
            "is_empty_at": False,
        }
        cache_mgr.add_to_cache(chat_id, cached, source="bot_dialogue_silent_stop")
        event.set_extra(MARK_HISTORY_SAVED, True)
        return True
    except Exception as exc:
        logger.warning("[互动中枢:bot-dialogue] 写入群缓存失败: %s", exc)
        return False


async def persist_private_user_message(context: Any, event: Any, merged_text: str = "") -> bool:
    """私聊静默不回时，将对端发来的完整消息写入 AstrBot 对话历史，防止下次失忆。"""
    if not event.is_private_chat() or event.get_extra(MARK_HISTORY_SAVED, False):
        return False
    manager = getattr(context, "conversation_manager", None)
    if manager is None:
        return False

    text = (merged_text or getattr(event, "message_str", "") or "").strip()
    chain = event.get_messages() if hasattr(event, "get_messages") else []
    media_tags = [
        f"[收到{type(c).__name__}]"
        for c in (chain or ())
        if type(c).__name__ in ("Image", "Video", "Record", "File")
    ]
    if media_tags:
        suffix = " ".join(media_tags)
        text = f"{text}\n{suffix}".strip() if text else suffix
    if not text:
        return False

    scope = str(event.unified_msg_origin)
    try:
        try:
            from astrbot.core.utils.session_lock import session_lock_manager
            lock_cm = session_lock_manager.acquire_lock(scope)
        except Exception:
            lock_cm = None

        async def _write() -> bool:
            cid = await manager.get_curr_conversation_id(scope)
            if not cid:
                cid = await manager.new_conversation(scope, platform_id=event.get_platform_id())
            conv = await manager.get_conversation(scope, cid)
            if conv is None:
                return False
            history = json.loads(conv.history or "[]")
            if history and isinstance(history[-1], dict) and history[-1].get("role") == "user":
                last_content = history[-1].get("content")
                if isinstance(last_content, list) and any(
                    isinstance(item, dict) and item.get("text") == text for item in last_content
                ):
                    event.set_extra(MARK_HISTORY_SAVED, True)
                    return True
                if isinstance(last_content, str) and last_content == text:
                    event.set_extra(MARK_HISTORY_SAVED, True)
                    return True
            history.append({"role": "user", "content": [{"type": "text", "text": text}]})
            await manager.update_conversation(scope, cid, history=history)
            event.set_extra(MARK_HISTORY_SAVED, True)
            return True

        if lock_cm is not None:
            async with lock_cm:
                return await _write()
        return await _write()
    except Exception as exc:
        logger.warning("[互动中枢:bot-dialogue] 写入私聊静默历史失败: %s", exc)
        return False


def apply_luoxi_segment_compat(event: Any, *, disable_in_private_bot_chat: bool) -> None:
    """按配置决定是否在与对端机器人私聊时跳过发言管道分段；群聊始终保留分段。"""
    if not disable_in_private_bot_chat:
        return
    if not event.is_private_chat():
        return
    if not event.get_extra(MARK_PEER_BOT, False):
        return
    event.set_extra("_luoxi_segment_wrapped", True)
