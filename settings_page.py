"""互动中枢 v1.1.0 原生 AstrBot 双页设置页（频度快捷预设、唤醒词、多机器人协调、会话闭嘴休眠与 2 项模型双向同步）。"""
import asyncio
import copy
import hashlib
import json
import math
from pathlib import Path

from astrbot.api import AstrBotConfig, logger
from astrbot.api.web import error_response, json_response, request
from astrbot.core.utils.astrbot_path import get_astrbot_config_path

from .calendar_bridge import DEFAULTS, connection_status, settings
from .config_ui import GROUPS, apply_groups, get_path, is_removed_key, set_path, sync_groups
from .settings_layout import (
    ADVANCED_SECTIONS,
    BASIC_CALENDAR,
    BASIC_LAYOUT,
    BASIC_SECTIONS,
    OPTION_LABELS,
    PAGE_BASIC,
    PAGES,
    SECTION_HELP,
    clean_hint,
    clean_label,
    conflicts,
    dependencies,
    locate,
    widget_kind,
)
from .utils.frequency_presets import public_presets
from .utils.wake_words import extract_plain_keywords, normalize_wake_words_list

NAME = "astrbot_plugin_LL_Interaction"
DISPLAY_NAME = "互动中枢"
SCHEMA = json.loads(Path(__file__).with_name("settings_schema.json").read_text(encoding="utf-8"))
COMMON = {
    path: (group, label, field)
    for group, (label, fields) in GROUPS.items()
    for field, (path, *_rest) in fields.items()
}
SAVE_LOCK = asyncio.Lock()

# 与 AstrBot 插件配置弹窗（_conf_schema.json）保持双向同步的 2 个模型字段
MODEL_PATHS = {
    "decision_ai_provider_id": "decision_ai_provider_id",
    "image_to_text_provider_id": "image_to_text_provider_id",
}

REMOVED_POPUP_KEYS = ("wake_provider", "private_image_to_text_provider_id")

MODEL_SCHEMA_DEFAULTS = {
    "decision_ai_provider_id": {
        "type": "string",
        "_special": "select_provider",
        "default": "",
        "description": "读空气判断模型",
    },
    "image_to_text_provider_id": {
        "type": "string",
        "_special": "select_provider",
        "default": "",
        "description": "群聊图片识别模型",
    },
}

EXTRA_SCHEMA_DEFAULTS = {
    "wake_words_enabled": {"type": "bool", "default": True, "description": "启用唤醒词与含义触发"},
    "wake_words_match_mode": {"type": "string", "options": ["包含", "开头"], "default": "包含", "description": "唤醒词匹配方式"},
    "wake_words": {"type": "list", "default": [], "description": "唤醒词与含义列表"},
    "wake_words_admin_only": {"type": "bool", "default": True, "description": "仅管理员可用 QQ 命令增删唤醒词"},
    "bot_dialogue_enabled": {"type": "bool", "default": True, "description": "启用多机器人对话协调"},
    "bot_dialogue_peer_bot_ids": {"type": "list", "default": [], "description": "对端机器人 QQ 号列表"},
    "bot_dialogue_session_whitelist": {"type": "list", "default": [], "description": "额外私聊白名单会话（UMO）"},
    "bot_dialogue_enable_private": {"type": "bool", "default": True, "description": "启用私聊协同与防抖"},
    "bot_dialogue_enable_group": {"type": "bool", "default": True, "description": "启用群聊多机器人连聊"},
    "bot_dialogue_aggregate_all_private": {"type": "bool", "default": False, "description": "普通好友私聊也合并连发消息"},
    "bot_dialogue_debounce_seconds": {"type": "float", "default": 3.2, "min": 0.3, "max": 20.0, "description": "连发消息防抖等待时长（秒）"},
    "bot_dialogue_incomplete_grace_seconds": {"type": "float", "default": 1.2, "min": 0.0, "max": 10.0, "description": "末尾像没说完时的额外宽限（秒）"},
    "bot_dialogue_max_wait_seconds": {"type": "float", "default": 16.0, "min": 2.0, "max": 60.0, "description": "单轮消息聚合最长等待上限（秒）"},
    "bot_dialogue_max_fragments_per_turn": {"type": "int", "default": 16, "min": 2, "max": 50, "description": "单轮最多收拢消息条数"},
    "bot_dialogue_processing_queue_timeout_seconds": {"type": "float", "default": 120.0, "min": 10.0, "max": 600.0, "description": "生成回复期间排队等待超时（秒）"},
    "bot_dialogue_group_pair_ttl_seconds": {"type": "float", "default": 180.0, "min": 15.0, "max": 3600.0, "description": "群聊自然连聊态保持时长（秒）"},
    "bot_dialogue_group_human_interrupt_mode": {"type": "string", "options": ["keep_context", "pause_pair"], "default": "keep_context", "description": "群内人类插话处理策略"},
    "bot_dialogue_bypass_gcp": {"type": "bool", "default": True, "description": "群内连聊期间绕过读空气拦截"},
    "bot_dialogue_disable_segment_in_private": {"type": "bool", "default": True, "description": "双机器人私聊关闭分段（整条发送）"},
    "bot_dialogue_enable_autonomous_stop": {"type": "bool", "default": True, "description": "允许 AI 觉得聊完时自主停话"},
    "bot_dialogue_enable_loop_breaker": {"type": "bool", "default": True, "description": "开启客套/复读死循环自动熔断"},
    "bot_dialogue_loop_break_threshold": {"type": "int", "default": 3, "min": 2, "max": 10, "description": "相似短句复读破环阈值（次）"},
    "bot_dialogue_farewell_pingpong_limit": {"type": "int", "default": 2, "min": 1, "max": 10, "description": "连续纯告别/客套附和上限（轮）"},
    "bot_dialogue_group_max_consecutive_turns": {"type": "int", "default": 15, "min": 0, "max": 500, "description": "群聊双机连续互聊轮次上限（0=不限）"},
    "bot_dialogue_group_cooldown_seconds": {"type": "float", "default": 900.0, "min": 10.0, "max": 7200.0, "description": "群聊触发上限/熔断后冷却时长（秒）"},
    "bot_dialogue_max_consecutive_turns": {"type": "int", "default": 0, "min": 0, "max": 500, "description": "私聊双机连续互聊轮次上限（0=不限）"},
    "bot_dialogue_loop_cooldown_seconds": {"type": "float", "default": 1800.0, "min": 10.0, "max": 7200.0, "description": "私聊触发熔断后的冷却时长（秒）"},
    "bot_dialogue_priority": {"type": "int", "default": 5000, "min": 0, "max": 1000000, "description": "入站协调处理器优先级"},
    "bot_dialogue_debug_log": {"type": "bool", "default": False, "description": "输出多机器人协调详细日志"},
    "shutup_require_admin": {"type": "bool", "default": False, "description": "仅管理员可用闭嘴/睡觉指令"},
    "shutup_mute_commands": {"type": "list", "default": ["闭嘴"], "description": "闭嘴指令词"},
    "shutup_unmute_commands": {"type": "list", "default": ["说话"], "description": "恢复说话指令词"},
    "shutup_sleep_commands": {"type": "list", "default": ["睡觉"], "description": "睡觉（全静音）指令词"},
    "shutup_wake_commands": {"type": "list", "default": ["醒醒"], "description": "醒醒（解除休眠）指令词"},
    "shutup_group_card_enabled": {"type": "bool", "default": False, "description": "启用群昵称状态倒计时显示"},
    "shutup_mute_reply": {"type": "text", "default": "好，我闭嘴了（{duration}）。", "description": "闭嘴时的回执文案"},
    "shutup_unmute_reply": {"type": "text", "default": "好，我恢复说话了。", "description": "恢复说话时的回执文案"},
    "shutup_sleep_reply": {"type": "text", "default": "好，我去睡觉了（{duration}）。", "description": "进入睡觉时的回执文案"},
    "shutup_wake_reply": {"type": "text", "default": "我醒啦。", "description": "醒来时的回执文案"},
    "shutup_group_card_mute_template": {"type": "string", "default": "{original_name}[闭嘴 {duration}]", "description": "闭嘴时群昵称模板"},
    "shutup_group_card_sleep_template": {"type": "string", "default": "{original_name}[睡觉 {duration}]", "description": "睡觉时群昵称模板"},
    "shutup_group_card_interval": {"type": "int", "default": 60, "min": 10, "max": 3600, "description": "群昵称倒计时刷新间隔（秒）"},
    "shutup_priority": {"type": "int", "default": 10000, "min": 0, "max": 1000000000, "description": "闭嘴/休眠守卫处理器优先级"},
}


def _plugin_config_path() -> Path:
    return Path(get_astrbot_config_path()) / f"{NAME}_config.json"


def _write_json_atomic(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def _strip_removed_keys(cfg: dict) -> None:
    for old_key in list(cfg.keys()):
        if is_removed_key(old_key):
            cfg.pop(old_key, None)


def load_config(models=None):
    path = Path(get_astrbot_config_path()) / f"{NAME}_web_settings.json"
    config = AstrBotConfig(config_path=str(path), schema=SCHEMA)
    apply_groups(config)
    _strip_removed_keys(config)
    if isinstance(models, dict):
        for key, target_path in MODEL_PATHS.items():
            if key in models:
                set_path(config, target_path, str(models.get(key) or ""))
    if isinstance(config.get("wake_words"), list):
        config["trigger_keywords"] = extract_plain_keywords(config)
    return sync_groups(config)


def _iter_fields(schema=SCHEMA, prefix=""):
    for key, spec in schema.items():
        if not prefix and (key in GROUPS or is_removed_key(key) or key in {"_luoxi_ui_version"}):
            continue
        path = prefix + key
        if spec.get("type") == "object" and isinstance(spec.get("items"), dict) and spec["items"]:
            yield from _iter_fields(spec["items"], path + ".")
            continue
        placement = locate(path)
        if placement is None:
            continue
        page, section = placement
        merged_spec = copy.deepcopy(spec)
        if path in COMMON and not prefix:
            group, _, name = COMMON[path]
            group_item = SCHEMA.get(group, {}).get("items", {}).get(name)
            if isinstance(group_item, dict):
                merged_spec = {**merged_spec, **group_item}
        if path in MODEL_SCHEMA_DEFAULTS:
            merged_spec = {**merged_spec, **MODEL_SCHEMA_DEFAULTS[path]}
        if path in EXTRA_SCHEMA_DEFAULTS:
            merged_spec = {**merged_spec, **EXTRA_SCHEMA_DEFAULTS[path]}
        yield path, {
            **merged_spec,
            "page": page,
            "section": section,
            "requires": dependencies(path, page, section),
        }


CALENDAR_FIELDS = {
    "respect_availability": (
        "主动消息遵守作息与免打扰",
        "在角色深睡、专注或社交电量过低时，暂停主动在群里找话题打扰。",
    ),
}

FIELD_MAP = dict(_iter_fields())
for extra_path, extra_spec in {**MODEL_SCHEMA_DEFAULTS, **EXTRA_SCHEMA_DEFAULTS}.items():
    if extra_path not in FIELD_MAP:
        placement = locate(extra_path)
        if placement is not None:
            page, section = placement
            FIELD_MAP[extra_path] = {
                **extra_spec,
                "page": page,
                "section": section,
                "requires": dependencies(extra_path, page, section),
            }

FIELD_MAP.update(
    {
        f"calendar_integration.{key}": {
            "type": "bool",
            "page": PAGE_BASIC,
            "section": BASIC_CALENDAR,
            "requires": [],
            "description": label,
            "hint": hint,
            "default": DEFAULTS[key],
        }
        for key, (label, hint) in CALENDAR_FIELDS.items()
    }
)

FIELD_ORDER = list(
    dict.fromkeys(
        [
            *(path for paths in BASIC_LAYOUT.values() for path in paths if path in FIELD_MAP),
            *FIELD_MAP,
        ]
    )
)


def field_value(config, path):
    if path.startswith("calendar_integration."):
        return settings(config)[path.split(".", 1)[1]]
    return get_path(config, path, FIELD_MAP[path].get("default"))


def version(config):
    return hashlib.sha256(json.dumps(config, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def read_effective(config, plugin_config=None):
    path = Path(config.config_path)
    saved = json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else {}
    combined = copy.deepcopy(dict(config))
    for key, value in saved.items():
        if is_removed_key(key):
            continue
        if isinstance(value, dict) and isinstance(combined.get(key), dict):
            combined[key].update(value)
        else:
            combined[key] = value
    apply_groups(combined)
    _strip_removed_keys(combined)
    popup_cfg = plugin_config if isinstance(plugin_config, dict) else None
    if popup_cfg is None:
        cfg_file = _plugin_config_path()
        if cfg_file.exists():
            try:
                popup_cfg = json.loads(cfg_file.read_text(encoding="utf-8-sig"))
            except Exception:
                popup_cfg = None
    for key, target_path in MODEL_PATHS.items():
        if isinstance(popup_cfg, dict) and key in popup_cfg:
            set_path(combined, target_path, str(popup_cfg.get(key) or ""))
        else:
            set_path(combined, target_path, str(get_path(config, target_path, "") or ""))
    if isinstance(combined.get("wake_words"), list):
        combined["trigger_keywords"] = extract_plain_keywords(combined)
    return sync_groups(combined)


def validate(path, value):
    if path == "wake_words":
        return normalize_wake_words_list(value)
    spec = FIELD_MAP[path]
    kind = spec["type"]
    accepted = {
        "bool": type(value) is bool,
        "int": type(value) is int,
        "float": type(value) in (int, float) and math.isfinite(value),
        "string": isinstance(value, str),
        "text": isinstance(value, str),
        "list": isinstance(value, list),
        "object": isinstance(value, dict),
    }
    if not accepted.get(kind, False):
        raise ValueError(f"{clean_label(path, spec.get('description', path))}的格式不正确。")
    if "options" in spec and value not in spec["options"]:
        raise ValueError(f"{clean_label(path, spec.get('description', path))}的选项无效。")
    for key, invalid in (("min", lambda v, bound: v < bound), ("max", lambda v, bound: v > bound)):
        bound = spec.get(key)
        if type(value) in (int, float) and type(bound) in (int, float) and invalid(value, bound):
            raise ValueError(f"{clean_label(path, spec.get('description', path))}超出取值范围。")
    return value


class SettingsPage:
    def __init__(self, plugin):
        self.plugin = plugin
        self.handlers = (self.snapshot, self.save)

    def register(self):
        for path, handler, method in zip(("settings", "settings/save"), self.handlers, ("GET", "POST")):
            self.plugin.context.register_web_api(f"/{NAME}/{path}", handler, [method], DISPLAY_NAME)

    def unregister(self):
        registrations = getattr(self.plugin.context, "registered_web_apis", None)
        if registrations is not None:
            registrations[:] = [
                entry
                for entry in registrations
                if not any(callable(value) and value in self.handlers for value in entry)
            ]

    def _sync_popup_models(self, candidate: dict) -> dict | None:
        popup_cfg = getattr(self.plugin, "_plugin_config", None)
        cfg_file = _plugin_config_path()
        previous: dict | None = None

        if cfg_file.exists():
            try:
                previous = json.loads(cfg_file.read_text(encoding="utf-8-sig"))
            except Exception:
                previous = None

        updated = copy.deepcopy(previous) if isinstance(previous, dict) else {}
        changed = False
        for old_k in REMOVED_POPUP_KEYS:
            if old_k in updated:
                updated.pop(old_k, None)
                changed = True
            if isinstance(popup_cfg, dict) and old_k in popup_cfg:
                popup_cfg.pop(old_k, None)
                changed = True
        for key, target_path in MODEL_PATHS.items():
            val = str(get_path(candidate, target_path, "") or "")
            if updated.get(key) != val:
                updated[key] = val
                changed = True
            if isinstance(popup_cfg, dict):
                popup_cfg[key] = val

        if changed or previous is None:
            if hasattr(popup_cfg, "save_config") and callable(popup_cfg.save_config):
                try:
                    popup_cfg.save_config()
                    return previous
                except Exception:
                    pass
            _write_json_atomic(cfg_file, updated)
        return previous

    def _restore_popup_models(self, previous: dict | None) -> None:
        if previous is None:
            return
        popup_cfg = getattr(self.plugin, "_plugin_config", None)
        if isinstance(popup_cfg, dict):
            popup_cfg.clear()
            popup_cfg.update(previous)
            if hasattr(popup_cfg, "save_config") and callable(popup_cfg.save_config):
                try:
                    popup_cfg.save_config()
                    return
                except Exception:
                    pass
        try:
            _write_json_atomic(_plugin_config_path(), previous)
        except Exception:
            pass

    async def snapshot(self):
        plugin_cfg = getattr(self.plugin, "_plugin_config", None)
        config = read_effective(self.plugin.config, plugin_config=plugin_cfg)
        providers = []
        for provider in self.plugin.context.get_all_providers():
            provider_id = provider.meta().id
            if provider_id:
                providers.append(provider_id)

        fields_data = []
        for path in FIELD_ORDER:
            spec = FIELD_MAP[path]
            wkind = widget_kind(path, spec["type"], spec.get("_special"), spec.get("options"))
            fields_data.append(
                {
                    "path": path,
                    "type": spec["type"],
                    "page": spec["page"],
                    "section": spec["section"],
                    "widget": wkind,
                    "label": clean_label(path, spec.get("description", path)),
                    "hint": clean_hint(path, spec.get("hint", "")),
                    "requires": spec["requires"],
                    "options": spec.get("options"),
                    "option_labels": OPTION_LABELS.get(path),
                    "special": spec.get("_special"),
                    "value": field_value(config, path),
                }
            )

        cal_connected, cal_note = connection_status(self.plugin.context)
        section_help = dict(SECTION_HELP)
        section_help[BASIC_CALENDAR] = cal_note

        return json_response(
            {
                "revision": version(config),
                "pages": list(PAGES),
                "sections_by_page": {
                    "basic": list(BASIC_SECTIONS),
                    "advanced": list(ADVANCED_SECTIONS),
                },
                "section_help": section_help,
                "fields": fields_data,
                "providers": sorted(set(providers)),
                "calendar_connected": cal_connected,
                "frequency_presets": public_presets(),
            }
        )

    async def save(self):
        body = await request.json(default={})
        if not isinstance(body, dict) or not isinstance(body.get("patch"), dict):
            return error_response("配置格式无效。", status_code=400)
        if len(json.dumps(body, ensure_ascii=False)) > 500000:
            return error_response("提交的配置过长。", status_code=400)
        async with SAVE_LOCK:
            config = self.plugin.config
            plugin_cfg = getattr(self.plugin, "_plugin_config", None)
            current = read_effective(config, plugin_config=plugin_cfg)
            if body.get("revision") != version(current):
                return error_response("设置已发生变化，请刷新后重试。", status_code=409)
            candidate = copy.deepcopy(current)
            try:
                patch = body["patch"]
                for path, value in patch.items():
                    if path not in FIELD_MAP:
                        raise ValueError(f"未知设置项：{path}")
                    cleaned = validate(path, value)
                    if path.startswith("calendar_integration."):
                        key = path.split(".", 1)[1]
                        stored = candidate.get("calendar_integration")
                        if not isinstance(stored, dict):
                            stored = candidate["calendar_integration"] = {}
                        stored[key] = cleaned
                    else:
                        set_path(candidate, path, cleaned)
                        if path == "wake_words":
                            candidate["trigger_keywords"] = extract_plain_keywords(candidate)
                changed = {path for path in patch if get_path(current, path) != get_path(candidate, path)}
                conflicts(lambda p: get_path(candidate, p), changed)
                sync_groups(candidate)
            except (ValueError, TypeError, OverflowError) as exc:
                return error_response(str(exc), status_code=400)
            if candidate == current:
                return json_response({"saved": True, "revision": version(current)})
            manager = getattr(self.plugin.context, "_star_manager", None)
            if manager is None:
                return error_response("AstrBot 插件管理器当前不可用。", status_code=503)
            prev_popup = None
            try:
                prev_popup = self._sync_popup_models(candidate)
                config.save_config(candidate)
                ok, _ = await manager.reload(NAME)
                if not ok:
                    raise RuntimeError("reload rejected")
            except Exception as exc:
                logger.error(f"[{DISPLAY_NAME}] 保存后重载失败：{type(exc).__name__}")
                try:
                    self._restore_popup_models(prev_popup)
                    config.save_config(current)
                    restored, _ = await manager.reload(NAME)
                except Exception:
                    restored = False
                message = "重载失败，已恢复原配置。" if restored else "重载失败，请检查 AstrBot 日志。"
                return error_response(message, status_code=500)
            return json_response({"saved": True, "revision": version(candidate)})
