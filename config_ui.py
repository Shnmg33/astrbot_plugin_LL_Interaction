"""Flat engine configuration group synchronization (v0.5.0: legacy web panel & dead compat keys removed)."""
import copy

GROUPS = {
    "basic": (
        "基本范围",
        {
            "enabled": ("enable_group_chat", True, "群聊读空气", "允许判断是否参与群聊；实际仍受群列表和概率限制。"),
            "groups": ("enabled_groups", [], "读空气群列表", "留空表示所有群；填写群号则仅对这些群生效。"),
            "history_messages": ("max_context_messages", 60, "参考历史条数", "用于理解最近群聊上下文。"),
            "debug": ("enable_debug_log", False, "详细调试日志", "排查问题时开启，平时建议关闭。"),
        },
    ),
    "judgment": (
        "AI 读空气判断",
        {
            "use_llm": ("luoxi_use_llm", True, "让 AI 判断是否插话", "开启：候选消息交给模型读空气；关闭：只按概率、@和关键词规则。"),
            "model": ("decision_ai_provider_id", "", "判断模型", "留空跟随当前会话模型；群主动预判断也共用此模型。"),
            "timeout_seconds": ("decision_ai_timeout", 30, "判断超时（秒）", "超时保持安静，不影响正式回复模型超时。"),
            "include_persona": ("decision_ai_include_persona", True, "判断时参考人格", "让判断模型结合当前角色人设决定是否接话。"),
            "candidate_probability": ("initial_probability", 0.05, "平时插话概率", "0～1，先随机筛候选再判断，避免每条消息都调模型。"),
        },
    ),
    "group_proactive": (
        "群冷场主动说话",
        {
            "enabled": ("enable_proactive_chat", True, "启用群冷场主动说话", "群安静一段时间后主动找话题。"),
            "groups": ("proactive_enabled_groups", [], "允许主动说话的群", "留空表示所有群；与读空气群列表独立。"),
            "idle_seconds": ("proactive_silence_threshold", 600, "群安静多久后考虑开口（秒）", "达到时长后再结合活跃度、免打扰、概率与冷却决定。"),
            "check_seconds": ("proactive_check_interval", 60, "检查间隔（秒）", "后台巡检周期，不代表每次都发言。"),
            "probability": ("proactive_probability", 0.3, "主动开口概率", "0～1，越低越安静。"),
            "cooldown_seconds": ("proactive_cooldown_duration", 1800, "主动说话冷却（秒）", "避免短时间内反复主动开口。"),
            "use_llm": ("enable_proactive_ai_judge", True, "开口前让 AI 判断是否合适", "避免不合时宜地打扰群聊。"),
            "quiet_enabled": ("proactive_enable_quiet_time", True, "启用夜间免打扰", "按服务器本地时间静默。"),
            "quiet_start": ("proactive_quiet_start", "23:00", "免打扰开始时间", "24 小时制，例如 23:00。"),
            "quiet_end": ("proactive_quiet_end", "07:00", "免打扰结束时间", "24 小时制，例如 07:00。"),
        },
    ),
}

REMOVED_TOP_KEYS = (
    "private_wake",
    "limits",
    "_luoxi_autonomy",
    "advanced",
    "enable_web_panel",
    "enable_private_chat",
    "enable_memory_injection",
    "memory_plugin_mode",
    "memory_insertion_timing",
    "enable_typing_simulator",
    "typing_speed",
    "typing_max_delay",
    "desktop_mode",
    "desktop_detected_env",
    "poke_reverse_on_poke_probability",
)

REMOVED_PREFIXES = (
    "private_",
    "web_panel",
    "_web_panel",
    "livingmemory_",
    "typing_",
    "desktop_",
)


def is_removed_key(key: str) -> bool:
    return key in REMOVED_TOP_KEYS or key.startswith(REMOVED_PREFIXES)


def get_path(data, path, default=None):
    current = data
    for key in path.split("."):
        if not isinstance(current, dict) or key not in current:
            return copy.deepcopy(default)
        current = current[key]
    return copy.deepcopy(current)


def set_path(data, path, value):
    keys = path.split(".")
    current = data
    for key in keys[:-1]:
        current = current.setdefault(key, {})
    current[keys[-1]] = copy.deepcopy(value)


def sync_groups(config):
    for group, (_, fields) in GROUPS.items():
        config[group] = {name: get_path(config, path, default) for name, (path, default, _, _) in fields.items()}
    for old_key in list(config.keys()):
        if is_removed_key(old_key):
            config.pop(old_key, None)
    config["_luoxi_ui_version"] = 4
    return config


def apply_groups(config):
    if config.get("_luoxi_ui_version") in (2, 3, 4):
        for group, (_, fields) in GROUPS.items():
            selected = config.get(group, {})
            if not isinstance(selected, dict):
                continue
            for name, (path, default, _, _) in fields.items():
                if name not in selected:
                    continue
                value = selected[name]
                if isinstance(default, bool) and not isinstance(value, bool):
                    continue
                set_path(config, path, value)
    return sync_groups(config)
