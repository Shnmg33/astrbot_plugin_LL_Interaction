"""会话状态机与防抖聚合/排队/熔断协调器。"""

from __future__ import annotations

import asyncio
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable

from .logic import (
    is_short_farewell_or_ack,
    is_substantive_new_topic,
    looks_incomplete,
    merge_texts,
    text_similarity,
)
from .settings import Settings


MEDIA_COMPONENT_NAMES = frozenset({"Image", "Face", "Record", "Video", "File", "Forward", "Share", "Json", "Music"})
HEADER_COMPONENT_NAMES = frozenset({"Reply", "At", "AtAll"})


def extract_plain_text(event: Any) -> str:
    """优先从事件纯文本或消息链提取可读文本。"""
    msg_str = getattr(event, "message_str", None)
    if isinstance(msg_str, str) and msg_str.strip():
        return msg_str.strip()
    chain = event.get_messages() if hasattr(event, "get_messages") else []
    parts = [
        str(getattr(c, "text", "") or "")
        for c in (chain or ())
        if type(c).__name__ == "Plain"
    ]
    return "".join(parts).strip()


def extract_media_components(event: Any) -> list[Any]:
    chain = event.get_messages() if hasattr(event, "get_messages") else []
    return [c for c in (chain or ()) if type(c).__name__ in MEDIA_COMPONENT_NAMES]


def transfer_temp_files(source_event: Any, target_event: Any) -> None:
    """把被合并事件的临时媒体文件所有权转移给最终主事件，避免提前清理。"""
    if source_event is target_event or source_event is None or target_event is None:
        return
    files = list(getattr(source_event, "_temporary_local_files", ()) or ())
    if not files:
        return
    for path in files:
        if hasattr(source_event, "untrack_temporary_local_file"):
            source_event.untrack_temporary_local_file(path)
        elif hasattr(source_event, "_temporary_local_files"):
            try:
                source_event._temporary_local_files.remove(path)
            except ValueError:
                pass
        if hasattr(target_event, "track_temporary_local_file"):
            target_event.track_temporary_local_file(path)
        elif hasattr(target_event, "_temporary_local_files"):
            if path not in target_event._temporary_local_files:
                target_event._temporary_local_files.append(path)


@dataclass
class Fragment:
    text: str
    media: list[Any]
    has_media: bool
    message_id: str
    timestamp: float
    explicit_trigger: bool = False


@dataclass
class DialogueSlot:
    scope: str
    peer_id: str
    is_group: bool

    state: str = "idle"  # idle | collecting | processing
    batch_id: str = ""
    leader_event: Any = None
    fragments: list[Fragment] = field(default_factory=list)
    batch_started_at: float = 0.0
    deadline: float = 0.0
    collect_signal: asyncio.Event = field(default_factory=asyncio.Event)

    processing_done: asyncio.Event = field(default_factory=asyncio.Event)
    processing_token: str = ""
    processing_started_at: float = 0.0
    watchdog_task: asyncio.Task[None] | None = None

    queued_leader_event: Any = None
    queued_fragments: list[Fragment] = field(default_factory=list)

    pair_active_until: float = 0.0
    last_activity_at: float = 0.0
    consecutive_turns: int = 0
    consecutive_similar: int = 0
    consecutive_farewell: int = 0
    recent_peer_texts: list[str] = field(default_factory=list)
    recent_self_texts: list[str] = field(default_factory=list)
    cooldown_until: float = 0.0
    last_stop_reason: str = ""
    paused: bool = False

    def __post_init__(self) -> None:
        self.processing_done.set()


@dataclass
class IngressOutcome:
    action: str  # "proceed" | "swallowed" | "silent_stop"
    fragment_count: int = 1
    merged_text: str = ""
    has_media: bool = False
    reason: str = ""
    processing_token: str = ""
    was_explicit_trigger: bool = False


class DialogueCoordinator:
    """管理所有 (会话, 对端机器人) 槽位的分段聚合、排队、群聊连聊态与熔断兜底。"""

    def __init__(
        self,
        settings: Settings,
        *,
        clock: Callable[[], float] = time.monotonic,
        plain_factory: Callable[[str], Any] | None = None,
    ) -> None:
        self.settings = settings
        self._clock = clock
        self._plain_factory = plain_factory
        self.slots: dict[tuple[str, str], DialogueSlot] = {}
        self._closing = False

    def update_settings(self, settings: Settings) -> None:
        self.settings = settings

    def get_slot(self, scope: str, peer_id: str, *, is_group: bool) -> DialogueSlot:
        key = (scope, str(peer_id))
        slot = self.slots.get(key)
        if slot is None:
            slot = DialogueSlot(scope=scope, peer_id=str(peer_id), is_group=is_group)
            self.slots[key] = slot
            if len(self.slots) > 512:
                self._prune_idle_slots()
        return slot

    def find_slot(self, scope: str, peer_id: str) -> DialogueSlot | None:
        return self.slots.get((scope, str(peer_id)))

    def _prune_idle_slots(self) -> None:
        now = self._clock()
        stale = [
            key
            for key, slot in self.slots.items()
            if slot.state == "idle"
            and slot.queued_leader_event is None
            and slot.pair_active_until <= now
            and slot.cooldown_until <= now
            and (now - slot.last_activity_at) > 1800
        ]
        for key in stale[:128]:
            self.slots.pop(key, None)

    def _reset_slot_if_expired_or_idle(self, slot: DialogueSlot, now: float) -> None:
        """冷却期自然结束或安静超过 15 分钟后，自动清零连续互聊计数，开启新一轮话题。"""
        if slot.cooldown_until > 0.0 and now >= slot.cooldown_until:
            slot.cooldown_until = 0.0
            slot.consecutive_turns = 0
            slot.consecutive_similar = 0
            slot.consecutive_farewell = 0
            slot.recent_peer_texts.clear()
            slot.recent_self_texts.clear()
            return
        if slot.last_activity_at and (now - slot.last_activity_at) > 900:
            slot.consecutive_turns = 0
            slot.consecutive_similar = 0
            slot.consecutive_farewell = 0
            slot.recent_peer_texts.clear()
            slot.recent_self_texts.clear()

    def is_group_pair_active(self, scope: str, peer_id: str) -> bool:
        slot = self.slots.get((scope, str(peer_id)))
        if slot is None or slot.paused:
            return False
        now = self._clock()
        if slot.is_group and slot.cooldown_until > now:
            return False
        return slot.pair_active_until > now

    def is_group_peer_cooling(self, scope: str, peer_id: str) -> bool:
        """群聊中对端机器人是否正处于硬上限/熔断冷却期（防止被读空气或注意力名单重新捞起）。"""
        slot = self.slots.get((scope, str(peer_id)))
        if slot is None or not slot.is_group or slot.paused:
            return False
        now = self._clock()
        if slot.cooldown_until > now:
            return True
        if slot.cooldown_until > 0.0 and now >= slot.cooldown_until:
            self._reset_slot_if_expired_or_idle(slot, now)
        return False

    def is_slot_busy(self, scope: str, peer_id: str) -> bool:
        slot = self.slots.get((scope, str(peer_id)))
        return bool(slot and slot.state in ("collecting", "processing"))

    def activate_group_pair(self, scope: str, peer_id: str) -> None:
        slot = self.get_slot(scope, peer_id, is_group=True)
        now = self._clock()
        if slot.cooldown_until > now:
            return
        slot.pair_active_until = now + self.settings.group_pair_ttl_seconds
        slot.last_activity_at = now

    def record_untracked_group_reply(self, scope: str, peer_id: str, reply_text: str = "") -> None:
        """群聊经普通读空气（未走防抖批次）回复对端机器人时，也计入连续互聊轮次与护栏。"""
        slot = self.get_slot(scope, peer_id, is_group=True)
        now = self._clock()
        if slot.cooldown_until > now:
            return
        self._reset_slot_if_expired_or_idle(slot, now)
        slot.last_activity_at = now
        slot.consecutive_turns += 1
        if reply_text.strip():
            slot.recent_self_texts.append(reply_text.strip())
            slot.recent_self_texts = slot.recent_self_texts[-6:]
        group_max = self.settings.group_max_consecutive_turns
        if group_max > 0 and slot.consecutive_turns >= group_max:
            slot.cooldown_until = now + self.settings.group_cooldown_seconds
            slot.pair_active_until = 0.0
            slot.last_stop_reason = f"group_max_turns({group_max})"
        else:
            slot.pair_active_until = now + self.settings.group_pair_ttl_seconds

    def deactivate_group_pair(self, scope: str, peer_id: str, reason: str = "") -> None:
        slot = self.slots.get((scope, str(peer_id)))
        if slot is not None:
            slot.pair_active_until = 0.0
            if reason:
                slot.last_stop_reason = reason

    def pause_group_pairs_for_human(self, scope: str) -> None:
        for (slot_scope, _), slot in self.slots.items():
            if slot_scope == scope and slot.is_group:
                slot.pair_active_until = 0.0

    def reset_scope(self, scope: str) -> int:
        count = 0
        for (slot_scope, _), slot in list(self.slots.items()):
            if slot_scope != scope:
                continue
            slot.pair_active_until = 0.0
            slot.cooldown_until = 0.0
            slot.consecutive_turns = 0
            slot.consecutive_similar = 0
            slot.consecutive_farewell = 0
            slot.recent_peer_texts.clear()
            slot.recent_self_texts.clear()
            slot.last_stop_reason = ""
            count += 1
        return count

    def set_scope_paused(self, scope: str, paused: bool) -> int:
        count = 0
        for (slot_scope, _), slot in self.slots.items():
            if slot_scope == scope:
                slot.paused = paused
                if paused:
                    slot.pair_active_until = 0.0
                count += 1
        return count

    def _make_fragment(self, event: Any, *, explicit_trigger: bool = False) -> Fragment:
        text = extract_plain_text(event)
        media = extract_media_components(event)
        msg_id = str(getattr(getattr(event, "message_obj", None), "message_id", "") or "")
        return Fragment(
            text=text,
            media=media,
            has_media=bool(media),
            message_id=msg_id,
            timestamp=self._clock(),
            explicit_trigger=explicit_trigger,
        )

    def _compute_next_deadline(self, slot: DialogueSlot, latest_text: str) -> float:
        now = self._clock()
        wait = self.settings.debounce_seconds
        if self.settings.incomplete_grace_seconds > 0 and looks_incomplete(latest_text):
            wait += self.settings.incomplete_grace_seconds
        hard_cap = slot.batch_started_at + self.settings.max_wait_seconds
        return min(now + wait, hard_cap)

    def _apply_merged_fragments(self, leader_event: Any, fragments: list[Fragment]) -> tuple[str, bool]:
        merged_text = merge_texts([frag.text for frag in fragments])
        has_media = any(frag.has_media for frag in fragments)
        if len(fragments) <= 1:
            return merged_text, has_media

        # 保留主事件头部的 At / Reply / AtAll 组件，其余替换为合并后的 Plain + 全部媒体组件
        original_chain = list(leader_event.get_messages() if hasattr(leader_event, "get_messages") else [])
        headers = [c for c in original_chain if type(c).__name__ in HEADER_COMPONENT_NAMES]
        new_chain: list[Any] = list(headers)

        if merged_text:
            plain_cls = self._plain_factory
            if plain_cls is None:
                for comp in original_chain:
                    if type(comp).__name__ == "Plain":
                        plain_cls = type(comp)
                        break
            if plain_cls is not None:
                new_chain.append(plain_cls(merged_text))

        for frag in fragments:
            new_chain.extend(frag.media)

        leader_event.message_str = merged_text
        msg_obj = getattr(leader_event, "message_obj", None)
        if msg_obj is not None:
            msg_obj.message_str = merged_text
            if new_chain or hasattr(msg_obj, "message"):
                msg_obj.message = new_chain
        return merged_text, has_media

    def _check_safety_breaker(
        self,
        slot: DialogueSlot,
        merged_text: str,
        has_media: bool,
        *,
        is_peer_bot: bool,
    ) -> str:
        """仅在极端复读/礼貌死循环或可选硬上限时返回停话原因；正常聊天返回空串。"""
        if not is_peer_bot:
            return ""
        now = self._clock()

        # 若冷却已到期或距离上次互动安静超过 15 分钟，自动重置连续计数，视为新一轮话题
        self._reset_slot_if_expired_or_idle(slot, now)

        cooldown_sec = (
            self.settings.group_cooldown_seconds
            if slot.is_group
            else self.settings.loop_cooldown_seconds
        )

        # 1. 如果处于熔断/硬上限冷却期：
        #    群聊严格静默至冷却结束（禁止长句自动破冰）；私聊保留长句新话题破冰
        if slot.cooldown_until > now:
            if not slot.is_group and is_substantive_new_topic(merged_text, has_media=has_media):
                slot.cooldown_until = 0.0
                slot.consecutive_turns = 0
                slot.consecutive_similar = 0
                slot.consecutive_farewell = 0
            else:
                return "cooldown_silent"

        # 2. 连续互聊硬轮次上限（群聊与私聊分别配置，0=不限）
        turn_limit = (
            self.settings.group_max_consecutive_turns
            if slot.is_group
            else self.settings.max_consecutive_turns
        )
        if turn_limit > 0 and slot.consecutive_turns >= turn_limit:
            slot.cooldown_until = now + cooldown_sec
            slot.last_stop_reason = (
                f"group_max_turns({turn_limit})" if slot.is_group else f"max_turns({turn_limit})"
            )
            return slot.last_stop_reason

        if not self.settings.enable_loop_breaker:
            return ""

        # 3. 连续纯告别/附和乒乓检测
        if is_short_farewell_or_ack(merged_text, has_media=has_media):
            last_self = slot.recent_self_texts[-1] if slot.recent_self_texts else ""
            if last_self and is_short_farewell_or_ack(last_self, has_media=False):
                slot.consecutive_farewell += 1
            elif slot.consecutive_farewell > 0:
                slot.consecutive_farewell += 1
            if slot.consecutive_farewell >= self.settings.farewell_pingpong_limit:
                slot.cooldown_until = now + cooldown_sec
                slot.last_stop_reason = f"farewell_pingpong({slot.consecutive_farewell})"
                return slot.last_stop_reason
        else:
            slot.consecutive_farewell = 0

        # 4. 连续高度重复短消息复读破环
        if merged_text and len(merged_text) <= 32:
            prev_peer = slot.recent_peer_texts[-1] if slot.recent_peer_texts else ""
            prev_self = slot.recent_self_texts[-1] if slot.recent_self_texts else ""
            sim = max(
                text_similarity(merged_text, prev_peer),
                text_similarity(merged_text, prev_self),
            )
            if sim >= 0.78:
                slot.consecutive_similar += 1
            else:
                slot.consecutive_similar = 0
            if slot.consecutive_similar >= self.settings.loop_break_threshold:
                slot.cooldown_until = now + cooldown_sec
                slot.last_stop_reason = f"repeat_loop({slot.consecutive_similar})"
                return slot.last_stop_reason
        else:
            slot.consecutive_similar = 0

        return ""

    async def handle_incoming(
        self,
        scope: str,
        peer_id: str,
        event: Any,
        *,
        is_group: bool,
        is_peer_bot: bool,
        explicit_trigger: bool = False,
    ) -> IngressOutcome:
        """核心入站协调：防抖收拢分段 + PROCESSING 期间无损排队 + 复读安全兜底。"""
        slot = self.get_slot(scope, peer_id, is_group=is_group)
        if slot.paused or self._closing:
            return IngressOutcome(action="proceed", fragment_count=1, merged_text=extract_plain_text(event))

        fragment = self._make_fragment(event, explicit_trigger=explicit_trigger)

        # Case 1: 正在防抖收拢中 -> 追加到当前主事件并重置静默倒计时
        if slot.state == "collecting" and slot.leader_event is not None:
            transfer_temp_files(event, slot.leader_event)
            slot.fragments.append(fragment)
            if len(slot.fragments) >= self.settings.max_fragments_per_turn:
                slot.deadline = self._clock()
            else:
                slot.deadline = self._compute_next_deadline(slot, fragment.text)
            slot.collect_signal.set()
            return IngressOutcome(action="swallowed", reason="merged_into_collecting")

        # Case 2: 我方正在思考/分段发送中 -> 第 1 条排队等本轮结束，第 2~N 条并入该排队者
        if slot.state == "processing":
            if slot.queued_leader_event is not None:
                transfer_temp_files(event, slot.queued_leader_event)
                slot.queued_fragments.append(fragment)
                return IngressOutcome(action="swallowed", reason="merged_into_queued")

            slot.queued_leader_event = event
            slot.queued_fragments = [fragment]
            try:
                await asyncio.wait_for(
                    slot.processing_done.wait(),
                    timeout=self.settings.processing_queue_timeout_seconds,
                )
            except asyncio.TimeoutError:
                # 兜底防死锁：强制结束旧 processing 状态
                self.finish_processing(scope, peer_id, token=slot.processing_token)
            except asyncio.CancelledError:
                if slot.queued_leader_event is event:
                    slot.queued_leader_event = None
                    slot.queued_fragments = []
                raise

            if self._closing or slot.paused:
                if slot.queued_leader_event is event:
                    slot.queued_leader_event = None
                    slot.queued_fragments = []
                return IngressOutcome(action="swallowed", reason="closing_or_paused")

            carried = list(slot.queued_fragments)
            slot.queued_leader_event = None
            slot.queued_fragments = []
            return await self._run_collecting_leader(
                slot,
                event,
                carried,
                is_peer_bot=is_peer_bot,
            )

        # Case 3: 空闲态 -> 作为本轮主事件启动防抖收集
        return await self._run_collecting_leader(
            slot,
            event,
            [fragment],
            is_peer_bot=is_peer_bot,
        )

    async def _run_collecting_leader(
        self,
        slot: DialogueSlot,
        leader_event: Any,
        initial_fragments: list[Fragment],
        *,
        is_peer_bot: bool,
    ) -> IngressOutcome:
        now = self._clock()
        slot.state = "collecting"
        slot.batch_id = uuid.uuid4().hex[:10]
        slot.leader_event = leader_event
        slot.fragments = list(initial_fragments)
        slot.batch_started_at = now
        latest_text = slot.fragments[-1].text if slot.fragments else ""
        if len(slot.fragments) >= self.settings.max_fragments_per_turn:
            slot.deadline = now
        else:
            slot.deadline = self._compute_next_deadline(slot, latest_text)
        slot.collect_signal.clear()

        try:
            while not self._closing and not slot.paused:
                remaining = slot.deadline - self._clock()
                if remaining <= 0 or len(slot.fragments) >= self.settings.max_fragments_per_turn:
                    break
                slot.collect_signal.clear()
                try:
                    await asyncio.wait_for(slot.collect_signal.wait(), timeout=remaining)
                except asyncio.TimeoutError:
                    break
        except asyncio.CancelledError:
            if slot.leader_event is leader_event and slot.state == "collecting":
                slot.state = "idle"
                slot.leader_event = None
                slot.fragments = []
            raise

        collected = list(slot.fragments)
        slot.leader_event = None
        slot.fragments = []

        if self._closing or slot.paused:
            slot.state = "idle"
            return IngressOutcome(action="swallowed", reason="closing_or_paused")

        merged_text, has_media = self._apply_merged_fragments(leader_event, collected)
        was_explicit = any(frag.explicit_trigger for frag in collected)

        # 安全熔断兜底检查（只拦截极端复读/告别乒乓/可选硬上限）
        stop_reason = self._check_safety_breaker(
            slot,
            merged_text,
            has_media,
            is_peer_bot=is_peer_bot,
        )
        if stop_reason:
            slot.state = "idle"
            slot.last_activity_at = self._clock()
            if slot.is_group:
                slot.pair_active_until = 0.0
            if merged_text:
                slot.recent_peer_texts.append(merged_text)
                slot.recent_peer_texts = slot.recent_peer_texts[-6:]
            return IngressOutcome(
                action="silent_stop",
                fragment_count=len(collected),
                merged_text=merged_text,
                has_media=has_media,
                reason=stop_reason,
                was_explicit_trigger=was_explicit,
            )

        # 切入 PROCESSING 状态，确保本轮推理+分段发送完成前不会交叉插话
        token = uuid.uuid4().hex[:12]
        slot.state = "processing"
        slot.processing_token = token
        slot.processing_started_at = self._clock()
        slot.processing_done.clear()
        slot.last_activity_at = slot.processing_started_at
        if merged_text:
            slot.recent_peer_texts.append(merged_text)
            slot.recent_peer_texts = slot.recent_peer_texts[-6:]
        self._start_watchdog(slot, token)

        return IngressOutcome(
            action="proceed",
            fragment_count=len(collected),
            merged_text=merged_text,
            has_media=has_media,
            processing_token=token,
            was_explicit_trigger=was_explicit,
        )

    def _start_watchdog(self, slot: DialogueSlot, token: str) -> None:
        if slot.watchdog_task is not None and not slot.watchdog_task.done():
            slot.watchdog_task.cancel()

        async def _guard() -> None:
            try:
                await asyncio.sleep(self.settings.processing_queue_timeout_seconds)
                self.finish_processing(slot.scope, slot.peer_id, token=token)
            except asyncio.CancelledError:
                return

        slot.watchdog_task = asyncio.create_task(_guard())

    def record_reply_sent(
        self,
        scope: str,
        peer_id: str,
        reply_text: str,
        *,
        is_group: bool,
        token: str = "",
    ) -> None:
        slot = self.get_slot(scope, peer_id, is_group=is_group)
        now = self._clock()
        slot.last_activity_at = now
        slot.consecutive_turns += 1
        if reply_text.strip():
            slot.recent_self_texts.append(reply_text.strip())
            slot.recent_self_texts = slot.recent_self_texts[-6:]
        if is_group:
            group_max = self.settings.group_max_consecutive_turns
            if group_max > 0 and slot.consecutive_turns >= group_max:
                slot.cooldown_until = now + self.settings.group_cooldown_seconds
                slot.pair_active_until = 0.0
                slot.last_stop_reason = f"group_max_turns({group_max})"
            else:
                slot.pair_active_until = now + self.settings.group_pair_ttl_seconds
        self.finish_processing(scope, peer_id, token=token)

    def record_autonomous_stop(
        self,
        scope: str,
        peer_id: str,
        *,
        reason: str = "autonomous_stop",
        token: str = "",
    ) -> None:
        slot = self.slots.get((scope, str(peer_id)))
        if slot is not None:
            slot.last_stop_reason = reason
            slot.last_activity_at = self._clock()
            if slot.is_group:
                slot.pair_active_until = 0.0
        self.finish_processing(scope, peer_id, token=token)

    def finish_processing(self, scope: str, peer_id: str, *, token: str = "") -> None:
        slot = self.slots.get((scope, str(peer_id)))
        if slot is None:
            return
        if token and slot.processing_token and slot.processing_token != token:
            return
        if slot.watchdog_task is not None and not slot.watchdog_task.done():
            slot.watchdog_task.cancel()
        slot.watchdog_task = None
        if slot.state == "processing":
            slot.state = "idle"
        slot.processing_token = ""
        slot.processing_done.set()

    def status_summary(self, scope: str | None = None) -> list[dict[str, Any]]:
        now = self._clock()
        rows: list[dict[str, Any]] = []
        for (slot_scope, peer_id), slot in sorted(self.slots.items()):
            if scope and slot_scope != scope:
                continue
            rows.append(
                {
                    "scope": slot_scope,
                    "peer_id": peer_id,
                    "is_group": slot.is_group,
                    "state": slot.state,
                    "paused": slot.paused,
                    "queued": len(slot.queued_fragments),
                    "turns": slot.consecutive_turns,
                    "pair_remaining_s": max(0, int(slot.pair_active_until - now)),
                    "cooldown_remaining_s": max(0, int(slot.cooldown_until - now)),
                    "last_stop_reason": slot.last_stop_reason,
                }
            )
        return rows

    async def close(self) -> None:
        self._closing = True
        tasks: list[asyncio.Task[None]] = []
        for slot in self.slots.values():
            slot.collect_signal.set()
            slot.processing_done.set()
            if slot.watchdog_task is not None and not slot.watchdog_task.done():
                slot.watchdog_task.cancel()
                tasks.append(slot.watchdog_task)
            slot.watchdog_task = None
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
