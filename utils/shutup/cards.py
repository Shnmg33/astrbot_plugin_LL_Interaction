"""可选的 QQ 群昵称倒计时显示与退出恢复。"""
from __future__ import annotations

import asyncio

from astrbot.api import logger

from .runtime import ACK
from .state import human, render
from .tiers import canonical


class Cards:
    def __init__(self, controller):
        self.ctrl = controller
        self.task = None
        self.lock = asyncio.Lock()

    def enabled(self) -> bool:
        return bool(self.ctrl.settings.group_card_enabled)

    def start(self) -> None:
        if self.enabled():
            self.task = asyncio.create_task(self.loop(), name="hub-shutup-card")

    async def track(self, event) -> None:
        if not self.enabled() or event.is_private_chat() or event.get_platform_name() != "aiocqhttp":
            return
        scope = canonical(event.unified_msg_origin)
        if scope not in self.ctrl.state.data["cards"]:
            self.ctrl.state.data["cards"][scope] = {
                "platform": event.get_platform_id(),
                "bot": str(event.get_self_id()),
                "group": str(event.get_group_id()),
                "saved": False,
                "applied": None,
            }
            self.ctrl.state.save()

    async def update(self, scope: str, restore: bool = False) -> None:
        async with self.lock:
            await self._update(scope, restore)

    async def _update(self, scope: str, restore: bool = False) -> None:
        entry = self.ctrl.state.data["cards"].get(scope)
        if not entry:
            return
        platform = self.ctrl.context.get_platform_inst(entry["platform"])
        bot = getattr(platform, "bot", None)
        if bot is None:
            return
        token = ACK.set((scope, asyncio.current_task()))
        try:
            info = await bot.call_action(
                "get_group_member_info",
                group_id=int(entry["group"]),
                user_id=int(entry["bot"]),
                no_cache=True,
            )
            current = str(info.get("card") or "")
            if not entry["saved"] or (entry["applied"] is not None and current != entry["applied"]):
                entry.update(
                    original_card=current,
                    original_name=current or str(info.get("nickname") or ""),
                    saved=True,
                )
                self.ctrl.state.save()
            axis = next((x for x in ("sleep", "mute") if self.ctrl.state.active(scope, x)), None)
            if restore or not axis or not self.enabled():
                if entry["applied"] is not None and current == entry["applied"]:
                    await bot.call_action(
                        "set_group_card",
                        group_id=int(entry["group"]),
                        user_id=int(entry["bot"]),
                        card=entry["original_card"],
                    )
                if restore and axis:
                    entry["applied"] = None
                else:
                    self.ctrl.state.data["cards"].pop(scope, None)
                self.ctrl.state.save()
                return
            remaining = self.ctrl.state.remaining(scope, axis)
            template = (
                self.ctrl.settings.group_card_sleep_template
                if axis == "sleep"
                else self.ctrl.settings.group_card_mute_template
            )
            card = render(
                template,
                original_name=entry["original_name"],
                duration=human(remaining),
                remaining="永久" if remaining is None else remaining,
                status="睡觉" if axis == "sleep" else "闭嘴",
            )[:60]
            if card != current:
                entry["applied"] = card
                self.ctrl.state.save()
                await bot.call_action(
                    "set_group_card",
                    group_id=int(entry["group"]),
                    user_id=int(entry["bot"]),
                    card=card,
                )
        except Exception as exc:
            logger.warning("[互动中枢:shutup] 群昵称更新失败：%s", type(exc).__name__)
        finally:
            ACK.reset(token)

    async def loop(self) -> None:
        while True:
            for scope in list(self.ctrl.state.data["cards"]):
                await self.update(scope)
            await asyncio.sleep(max(10, min(3600, int(self.ctrl.settings.group_card_interval))))

    async def close(self) -> None:
        if self.task:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
        for scope in list(self.ctrl.state.data["cards"]):
            await self.update(scope, restore=True)
