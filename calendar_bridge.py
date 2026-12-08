"""连接 Life Mesh 生命中枢（优先）与旧版泠汐日程表（回退），统一仲裁读空气与群主动发言。"""
import asyncio
from dataclasses import dataclass, field
import math
from typing import Any

NAME = "astrbot_plugin_LL_Interaction"
LIFE_CORE = "astrbot_plugin_life_core"
CALENDAR = "astrbot_plugin_lingxi_schedule"
DEFAULTS = {"respect_availability": True}


@dataclass(frozen=True)
class _BridgeActionRequest:
    actor_id: str
    scope: str
    action_kind: str
    sender_id: str = ""
    is_group: bool = False
    is_direct_mention: bool = False
    is_admin: bool = False
    payload: dict[str, Any] = field(default_factory=dict)


def settings(config):
    stored = config.get("calendar_integration", {})
    if not isinstance(stored, dict):
        stored = {}
    return {key: stored.get(key, default) is not False for key, default in DEFAULTS.items()}


def plugin_instance(context, name):
    getter = getattr(context, "get_all_stars", None)
    if not callable(getter):
        return None
    return next(
        (
            star.star_cls
            for star in (getter() or [])
            if getattr(star, "name", "") == name and getattr(star, "activated", True) and getattr(star, "star_cls", None)
        ),
        None,
    )


def enabled(context, option):
    plugin = plugin_instance(context, NAME)
    return settings(getattr(plugin, "config", {}))[option]


def _resolve_life_core(core_plugin):
    if core_plugin is None:
        return None
    return getattr(core_plugin, "runtime", None) or getattr(core_plugin, "core", None)


def _coerce_score(value: Any, default: float = 80.0) -> float:
    """将精力/社交电量转为有限浮点数；保留 0/0.0，仅在缺失、空值、布尔或非有限值时回退默认值。"""
    if value is None or isinstance(value, bool):
        return default
    if isinstance(value, str) and not value.strip():
        return default
    try:
        num = float(value)
    except (TypeError, ValueError):
        return default
    return num if math.isfinite(num) else default


def connection_status(context) -> tuple[bool, str]:
    """返回 (是否已接入作息/日程系统, 中文来源说明)。"""
    core_plugin = plugin_instance(context, LIFE_CORE)
    if _resolve_life_core(core_plugin) is not None:
        return True, "已接入 Life Mesh 生命中枢（自动读取作息、精力与社交电量）。"
    cal_plugin = plugin_instance(context, CALENDAR)
    if cal_plugin is not None and callable(getattr(cal_plugin, "proactive_schedule", None)):
        return True, "已接入泠汐日程表。"
    return False, "当前实例未加载生命中枢或日程表，此开关暂时不会拦截发言。"


def _life_core_state(context, scope: str, account: str = ""):
    core_plugin = plugin_instance(context, LIFE_CORE)
    core = _resolve_life_core(core_plugin)
    if core is None:
        return None
    try:
        actor_id = (
            core.resolve_actor(str(account or ""), str(scope or ""))
            if hasattr(core, "resolve_actor")
            else (getattr(core, "primary_actor", "") or "luoxi")
        )
        is_group = ":GroupMessage:" in str(scope or "")
        req = _BridgeActionRequest(
            actor_id=actor_id,
            scope=str(scope or ""),
            action_kind="proactive_send:group_chat_plus",
            is_group=is_group,
        )
        decision = core.can_act(req)
        allow = bool(getattr(decision, "allow", True))
        reason = str(getattr(decision, "reason", "") or "")

        ctx: dict[str, Any] = {}
        try:
            slots, _ = core.board.get_slots_fast(
                actor_ids=[actor_id],
                namespaces=["schedule", "mood", "world"],
                viewer_actor_id=actor_id,
                scope=str(scope or ""),
                is_group=is_group,
            )
            for s in slots or []:
                ns, k, pl = s.get("namespace"), s.get("key"), s.get("payload") or {}
                if ns == "schedule" and k == "presence":
                    ctx["schedule"] = pl
                elif ns == "mood" and k == "current":
                    ctx["mood"] = pl
                    if allow and is_group:
                        energy = _coerce_score(pl.get("energy"), 80.0)
                        soc = _coerce_score(pl.get("social_battery"), 80.0)
                        if energy < 16.0 or soc < 18.0:
                            allow = False
                            reason = "low_energy_or_social_battery"
                elif ns == "world" and k == "location":
                    ctx["location"] = pl
        except Exception:
            pass
        return {"allow": allow, "reason": reason, "context": ctx}
    except Exception:
        return None


async def calendar_state(context, scope, account=""):
    life_state = _life_core_state(context, scope, account)
    if life_state is not None:
        return life_state
    plugin = plugin_instance(context, CALENDAR)
    method = getattr(plugin, "proactive_schedule", None)
    if method:
        try:
            return await asyncio.wait_for(method(scope, account), 3)
        except Exception:
            return {"allow": False, "context": {}}
    return None


async def calendar_allows(context, scope):
    if not enabled(context, "respect_availability"):
        return True
    state = await calendar_state(context, scope)
    return state is None or bool(state.get("allow", True))
