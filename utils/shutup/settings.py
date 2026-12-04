"""会话闭嘴与休眠控制配置解析、校验与旧插件配置迁移。"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

SHUTUP_DEFAULTS: dict[str, tuple[list[str], str]] = {
    "mute": (["闭嘴"], "好，我闭嘴了（{duration}）。"),
    "unmute": (["说话"], "好，我恢复说话了。"),
    "sleep": (["睡觉"], "好，我去睡觉了（{duration}）。"),
    "wake": (["醒醒"], "我醒啦。"),
}


def validate_shutup_command_lists(
    mute: Any, unmute: Any, sleep: Any, wake: Any
) -> dict[str, list[str]]:
    """校验四组指令词列表：均不能为空、每条 1~64 非空白字符、四组间不可重名。"""
    seen: set[str] = set()
    result: dict[str, list[str]] = {}
    for action, raw in (("mute", mute), ("unmute", unmute), ("sleep", sleep), ("wake", wake)):
        if not isinstance(raw, list) or not raw:
            raise ValueError("闭嘴/说话/睡觉/醒醒四组指令列表均不能为空。")
        words: list[str] = []
        for item in raw:
            if not isinstance(item, str) or not item.strip() or any(c.isspace() for c in item.strip()) or len(item.strip()) > 64:
                raise ValueError("闭嘴/休眠指令须为 1～64 个非空白字符。")
            word = item.strip()
            if word in words:
                continue
            if word in seen:
                raise ValueError(f"四组闭嘴/休眠指令不能重名：{word}")
            words.append(word)
            seen.add(word)
        if not words:
            raise ValueError("闭嘴/说话/睡觉/醒醒四组指令列表均不能为空。")
        result[action] = words
    return result


def extract_legacy_shutup_config(legacy_cfg: Mapping[str, Any] | None) -> dict[str, Any]:
    """将旧 astrbot_plugin_lingxi_shutup_config.json 的嵌套结构扁平化为 shutup_* 键。"""
    cfg = legacy_cfg if isinstance(legacy_cfg, Mapping) else {}
    out: dict[str, Any] = {}
    if "require_admin" in cfg:
        out["shutup_require_admin"] = bool(cfg["require_admin"])
    if "priority" in cfg:
        try:
            out["shutup_priority"] = max(0, min(1000000000, int(cfg["priority"])))
        except (TypeError, ValueError):
            pass
    for action, (def_cmds, def_reply) in SHUTUP_DEFAULTS.items():
        block = cfg.get(action)
        if isinstance(block, Mapping):
            cmds = block.get("commands")
            if isinstance(cmds, list) and cmds:
                out[f"shutup_{action}_commands"] = [str(x).strip() for x in cmds if str(x).strip()]
            else:
                out[f"shutup_{action}_commands"] = list(def_cmds)
            if "reply" in block:
                out[f"shutup_{action}_reply"] = str(block.get("reply") or "")
            else:
                out[f"shutup_{action}_reply"] = def_reply
    gc = cfg.get("group_card")
    if isinstance(gc, Mapping):
        if "enabled" in gc:
            out["shutup_group_card_enabled"] = bool(gc["enabled"])
        if "mute_template" in gc:
            out["shutup_group_card_mute_template"] = str(gc["mute_template"] or "{original_name}[闭嘴 {duration}]")
        if "sleep_template" in gc:
            out["shutup_group_card_sleep_template"] = str(gc["sleep_template"] or "{original_name}[睡觉 {duration}]")
        if "interval" in gc:
            try:
                out["shutup_group_card_interval"] = max(10, min(3600, int(gc["interval"])))
            except (TypeError, ValueError):
                pass
    return out


@dataclass(frozen=True)
class ShutupSettings:
    require_admin: bool = False
    priority: int = 10000
    mute_commands: tuple[str, ...] = ("闭嘴",)
    mute_reply: str = "好，我闭嘴了（{duration}）。"
    unmute_commands: tuple[str, ...] = ("说话",)
    unmute_reply: str = "好，我恢复说话了。"
    sleep_commands: tuple[str, ...] = ("睡觉",)
    sleep_reply: str = "好，我去睡觉了（{duration}）。"
    wake_commands: tuple[str, ...] = ("醒醒",)
    wake_reply: str = "我醒啦。"
    group_card_enabled: bool = False
    group_card_mute_template: str = "{original_name}[闭嘴 {duration}]"
    group_card_sleep_template: str = "{original_name}[睡觉 {duration}]"
    group_card_interval: int = 60

    @property
    def commands_map(self) -> dict[str, list[str]]:
        return {
            "mute": list(self.mute_commands),
            "unmute": list(self.unmute_commands),
            "sleep": list(self.sleep_commands),
            "wake": list(self.wake_commands),
        }

    def reply_template(self, action: str) -> str:
        return {
            "mute": self.mute_reply,
            "unmute": self.unmute_reply,
            "sleep": self.sleep_reply,
            "wake": self.wake_reply,
        }.get(action, SHUTUP_DEFAULTS[action][1])

    @classmethod
    def from_config(cls, config: Mapping[str, Any] | None) -> "ShutupSettings":
        cfg = config if isinstance(config, Mapping) else {}
        try:
            prio = max(0, min(1000000000, int(cfg.get("shutup_priority", 10000))))
        except (TypeError, ValueError):
            prio = 10000
        try:
            interval = max(10, min(3600, int(cfg.get("shutup_group_card_interval", 60))))
        except (TypeError, ValueError):
            interval = 60

        raw_mute = cfg.get("shutup_mute_commands", SHUTUP_DEFAULTS["mute"][0])
        raw_unmute = cfg.get("shutup_unmute_commands", SHUTUP_DEFAULTS["unmute"][0])
        raw_sleep = cfg.get("shutup_sleep_commands", SHUTUP_DEFAULTS["sleep"][0])
        raw_wake = cfg.get("shutup_wake_commands", SHUTUP_DEFAULTS["wake"][0])
        try:
            cmds = validate_shutup_command_lists(raw_mute, raw_unmute, raw_sleep, raw_wake)
        except ValueError:
            cmds = {k: list(v[0]) for k, v in SHUTUP_DEFAULTS.items()}

        return cls(
            require_admin=bool(cfg.get("shutup_require_admin", False)),
            priority=prio,
            mute_commands=tuple(cmds["mute"]),
            mute_reply=str(cfg.get("shutup_mute_reply", SHUTUP_DEFAULTS["mute"][1])),
            unmute_commands=tuple(cmds["unmute"]),
            unmute_reply=str(cfg.get("shutup_unmute_reply", SHUTUP_DEFAULTS["unmute"][1])),
            sleep_commands=tuple(cmds["sleep"]),
            sleep_reply=str(cfg.get("shutup_sleep_reply", SHUTUP_DEFAULTS["sleep"][1])),
            wake_commands=tuple(cmds["wake"]),
            wake_reply=str(cfg.get("shutup_wake_reply", SHUTUP_DEFAULTS["wake"][1])),
            group_card_enabled=bool(cfg.get("shutup_group_card_enabled", False)),
            group_card_mute_template=str(
                cfg.get("shutup_group_card_mute_template", "{original_name}[闭嘴 {duration}]")
            ),
            group_card_sleep_template=str(
                cfg.get("shutup_group_card_sleep_template", "{original_name}[睡觉 {duration}]")
            ),
            group_card_interval=interval,
        )
