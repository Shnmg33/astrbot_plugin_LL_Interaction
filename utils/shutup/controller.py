"""原生会话闭嘴与休眠控制器（整合进互动中枢，修复 Life Mesh .runtime 软联动）。"""
from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from astrbot.api import logger

from .cards import Cards
from .runtime import ACK, RuntimeGuards
from .settings import ShutupSettings
from .state import State, human, parse_duration, render
from .tiers import canonical

PLUGIN_NAME = "astrbot_plugin_LL_Interaction"
ACTIONS = {
    "mute": ("mute", True),
    "unmute": ("mute", False),
    "sleep": ("sleep", True),
    "wake": ("sleep", False),
}


class ShutupController:
    def __init__(self, host: Any, config: Any, data_dir: str | Path):
        self.host = host
        self.context = host.context
        self.config = config
        self.settings = ShutupSettings.from_config(config)
        self.commands = self.settings.commands_map
        self.state = State(Path(data_dir) / "shutup_sessions.json")
        self.cards = Cards(self)
        self.guards: RuntimeGuards | None = None
        self.active = True

    async def start(self) -> None:
        self.guards = RuntimeGuards(self)
        self.guards.install()
        self.cards.start()

    def on_loaded(self) -> None:
        if self.guards:
            self.guards.install_platforms()
            self.guards.install_background()

    async def close(self) -> None:
        await self.cards.close()
        self.active = False
        if self.guards:
            await self.guards.close()

    def is_sleeping(self, scope: str) -> bool:
        return self.active and self.state.active(scope, "sleep")

    def is_silenced(self, scope: str) -> bool:
        return self.active and (self.state.active(scope, "mute") or self.state.active(scope, "sleep"))

    def status_label(self, scope: str) -> str:
        if self.is_sleeping(scope):
            rem = self.state.remaining(scope, "sleep")
            return f"睡觉中（剩余 {human(rem)}）"
        if self.is_silenced(scope):
            rem = self.state.remaining(scope, "mute")
            return f"闭嘴中（剩余 {human(rem)}）"
        return "正常活跃"

    def parse(self, event) -> tuple[str, str] | None:
        text = (event.get_message_str() or "").strip()
        try:
            cfg = self.context.get_config(umo=event.unified_msg_origin)
        except Exception:
            cfg = {}
        prefixes = cfg.get("wake_prefix", []) if isinstance(cfg, dict) else []
        if isinstance(prefixes, str):
            prefixes = [prefixes]
        for prefix in sorted((x for x in prefixes if isinstance(x, str) and x), key=len, reverse=True):
            if text.startswith(prefix):
                text = text[len(prefix) :].strip()
                break
        for action, names in self.commands.items():
            for name in names:
                if text == name:
                    return action, ""
                if text.startswith(name) and len(text) > len(name) and text[len(name)].isspace():
                    return action, text[len(name) :].strip()
        return None

    async def allowed(self, event) -> bool:
        cfg = self.context.get_config(umo=event.unified_msg_origin)
        plugins = cfg.get("plugin_set", ["*"])
        if "*" not in plugins and PLUGIN_NAME not in plugins:
            return False
        disabled = cfg.get("disabled_plugins", []) if hasattr(cfg, "get") else []
        if isinstance(disabled, (list, tuple, set)) and PLUGIN_NAME in disabled:
            return False
        try:
            from astrbot.core.star.session_plugin_manager import SessionPluginManager
        except ImportError:
            SessionPluginManager = None
        if SessionPluginManager is not None:
            if not await SessionPluginManager.is_plugin_enabled_for_session(event.unified_msg_origin, PLUGIN_NAME):
                return False
        if str(event.get_self_id()) == str(event.get_sender_id()):
            return False
        settings = cfg.get("platform_settings", {})
        admin = event.get_extra("_api_key_allow_admin_role") is not False and str(event.get_sender_id()) in [
            str(x) for x in cfg.get("admins_id", [])
        ]
        ids = [str(x).strip() for x in settings.get("id_whitelist", []) if str(x).strip()]
        bypass = admin and settings.get(
            "wl_ignore_admin_on_friend" if event.is_private_chat() else "wl_ignore_admin_on_group",
            False,
        )
        if settings.get("enable_id_white_list") and ids and not bypass and event.get_platform_name() != "webchat":
            if event.unified_msg_origin not in ids and str(event.get_group_id()).strip() not in ids:
                return False
        return True

    async def handle_control_event(self, event) -> bool:
        parsed = self.parse(event)
        if parsed is None or not await self.allowed(event):
            return False
        cfg = self.context.get_config(umo=event.unified_msg_origin)
        admin = event.get_extra("_api_key_allow_admin_role") is not False and str(event.get_sender_id()) in [
            str(x) for x in cfg.get("admins_id", [])
        ]
        if self.settings.require_admin and not admin:
            if not self.is_silenced(event.unified_msg_origin):
                await self.ack(event, "只有 AstrBot 管理员可以使用此指令。")
            event.stop_event()
            return True
        action, arg = parsed
        axis, enable = ACTIONS[action]
        if not enable and arg:
            await self.ack(event, "恢复指令不带时长。")
            event.stop_event()
            return True
        try:
            seconds = parse_duration(arg) if enable else None
        except ValueError as exc:
            await self.ack(event, str(exc))
            event.stop_event()
            return True
        scope = canonical(event.unified_msg_origin)
        elapsed = self.state.elapsed(scope, axis)
        self.state.change(scope, axis, enable, seconds)
        if enable and not event.is_private_chat():
            gid = str(event.get_group_id() or "").strip()
            cancel_poke = getattr(self.host, "_cancel_group_poke_task", None)
            if gid and callable(cancel_poke):
                try:
                    cancel_poke(gid)
                except Exception:
                    pass
        if axis == "sleep" and enable and self.guards:
            self.guards.cancel(scope, asyncio.current_task())
        self._sync_life_mesh(event, scope, axis, enable, seconds)
        template = self.settings.reply_template(action)
        label = human(seconds if enable else elapsed)
        reply = render(
            template,
            duration=label,
            seconds=("永久" if seconds is None else seconds) if enable else elapsed,
        )
        await self.cards.track(event)
        await self.cards.update(scope)
        await self.ack(event, reply)
        event.stop_event()
        return True

    def _find_star(self, name: str):
        getter = getattr(self.context, "get_all_stars", None)
        if not callable(getter):
            return None
        try:
            for meta in getter() or []:
                if (
                    getattr(meta, "name", "") == name
                    and getattr(meta, "activated", True)
                    and getattr(meta, "star_cls", None)
                ):
                    return meta.star_cls
        except Exception:
            return None
        return None

    def _sync_life_mesh(self, event, scope: str, axis: str, enable: bool, seconds: int | None) -> None:
        """软联动 Life Mesh：兼容 life_core.runtime（修复旧插件只读 .core 导致不生效的问题）。"""
        core_plugin = self._find_star("astrbot_plugin_life_core")
        core = (getattr(core_plugin, "runtime", None) or getattr(core_plugin, "core", None)) if core_plugin else None
        if core is None:
            return
        try:
            actor_id = (
                core.resolve_actor(str(event.get_self_id() or ""), scope)
                if hasattr(core, "resolve_actor")
                else (getattr(core, "primary_actor", "") or "luoxi")
            )
        except Exception:
            actor_id = getattr(core, "primary_actor", "") or "luoxi"
        dur = float(seconds) if seconds is not None else None
        guard_plugin = self._find_star("astrbot_plugin_life_guard")
        guard = getattr(guard_plugin, "engine", None) if guard_plugin else None
        if guard is not None:
            try:
                if axis == "mute" and hasattr(guard, "set_mute"):
                    guard.set_mute(
                        core,
                        actor_id=actor_id,
                        scope=scope,
                        enabled=enable,
                        duration_seconds=dur,
                        reason="闭嘴指令",
                        initiator="user",
                    )
                elif axis == "sleep" and hasattr(guard, "set_freeze"):
                    guard.set_freeze(
                        core,
                        actor_id=actor_id,
                        scope=scope,
                        enabled=enable,
                        duration_seconds=dur,
                        reason="睡觉指令",
                        initiator="user",
                    )
            except Exception as exc:
                logger.warning("[互动中枢:shutup] 同步 life_guard 失败：%s", exc)
        if axis == "sleep" and event.is_private_chat():
            sched_plugin = self._find_star("astrbot_plugin_life_schedule")
            sched = getattr(sched_plugin, "engine", None) if sched_plugin else None
            if sched is not None and hasattr(sched, "actor_adjust_rhythm"):
                try:
                    sched.actor_adjust_rhythm(
                        core,
                        actor_id=actor_id,
                        mode="sleep_early" if enable else "reset",
                        reason="私聊睡觉/醒醒指令",
                    )
                except Exception as exc:
                    logger.warning("[互动中枢:shutup] 同步 life_schedule 失败：%s", exc)
            world_plugin = self._find_star("astrbot_plugin_life_world")
            weng = getattr(world_plugin, "engine", None) if world_plugin else None
            if weng is not None and hasattr(weng, "_service") and hasattr(weng, "_find_actor_room"):
                try:
                    svc = weng._service(core)
                    own_rm = weng._find_actor_room(svc, actor_id, prefer_own_bedroom=True)
                    if own_rm:
                        svc.apply_activity_trace(
                            actor_id=actor_id,
                            room_id=own_rm,
                            trace_kind="sleep_start" if enable else "sleep_wake",
                        )
                except Exception as exc:
                    logger.warning("[互动中枢:shutup] 同步 life_world 失败：%s", exc)

    async def ack(self, event, text: str) -> None:
        if not text.strip():
            return
        token = ACK.set((canonical(event.unified_msg_origin), asyncio.current_task()))
        try:
            await event.send(event.plain_result(text))
        finally:
            ACK.reset(token)

    async def on_receive(self, event) -> None:
        if event.is_stopped():
            return
        if await self.handle_control_event(event):
            return
        if self.is_silenced(event.unified_msg_origin) and not self.is_sleeping(event.unified_msg_origin):
            if str(event.get_self_id()) != str(event.get_sender_id()) and self.guards:
                await self.guards.keep_muted_context(event)

    async def on_decorating_result(self, event) -> None:
        if self.guards and self.guards.model_message(event.get_result()) and self.is_silenced(event.unified_msg_origin):
            event.clear_result()
