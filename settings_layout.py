"""互动中枢 v1.1.0 双页（基础设置 / 高级设置）布局、白话文案、友好控件与关联校验规则。"""
import re

from .config_ui import is_removed_key
from .utils.shutup.settings import validate_shutup_command_lists

PAGE_BASIC = "basic"
PAGE_ADVANCED = "advanced"

PAGES = (
    {"id": PAGE_BASIC, "label": "基础设置", "summary": "常用核心开关与参数，日常使用只看这一页就够了。"},
    {"id": PAGE_ADVANCED, "label": "高级设置", "summary": "以下为进阶微调与详细文案参数，日常保持默认即可，需要精细调节时再展开。"},
)

# 第一页（基础设置）7 张场景化卡片
BASIC_GROUP = "群聊读空气"
BASIC_PROACTIVE = "群冷场主动找话题"
BASIC_POKE = "戳一戳互动玩法"
BASIC_BOT_DIALOGUE = "多机器人协同与私聊防抖"
BASIC_SHUTUP = "会话闭嘴与休眠控制"
BASIC_HABITS = "看图、解析与拟人习惯"
BASIC_CALENDAR = "作息与日程联动"

BASIC_SECTIONS = (
    BASIC_GROUP,
    BASIC_PROACTIVE,
    BASIC_POKE,
    BASIC_BOT_DIALOGUE,
    BASIC_SHUTUP,
    BASIC_HABITS,
    BASIC_CALENDAR,
)

# 第二页（高级设置）9 个清晰折叠主题（已彻底移除「历史与环境兼容项」）
ADV_TRIGGERS = "读空气触发与过滤"
ADV_ATTENTION = "注意力、情绪与频率算法"
ADV_WAIT = "群聊等待窗口与并发"
ADV_PROACTIVE = "群主动消息进阶微调"
ADV_POKE = "戳一戳细节参数"
ADV_BOT_DIALOGUE = "多机器人协调进阶参数"
ADV_SHUTUP = "闭嘴与休眠文案及进阶"
ADV_PROMPT = "提示词、上下文与内容过滤"
ADV_SYSTEM = "图片缓存、日志与指令权限"

ADVANCED_SECTIONS = (
    ADV_TRIGGERS,
    ADV_ATTENTION,
    ADV_WAIT,
    ADV_PROACTIVE,
    ADV_POKE,
    ADV_BOT_DIALOGUE,
    ADV_SHUTUP,
    ADV_PROMPT,
    ADV_SYSTEM,
)

SECTION_HELP = {
    BASIC_GROUP: "决定机器人在群里平时什么时候插话、叫什么称呼/唤醒词会触发、群友连发时是否等待合并，以及参考多少条聊天记录。",
    BASIC_PROACTIVE: "当群里冷场一段时间后，让机器人主动找个合适的话题聊两句。",
    BASIC_POKE: "被群友或好友戳一戳时的互动玩法（反戳、发 QQ 表情、正常回话）与防刷屏冷却。",
    BASIC_BOT_DIALOGUE: "协调多个机器人互聊（聚合分段、私聊免分段防雪崩、群内连聊、适时停话），也可顺带为普通好友私聊开启连发防抖合并。",
    BASIC_SHUTUP: "单会话独立控制「闭嘴 / 说话」（仅静默 AI，保留上下文与插件命令）与「睡觉 / 醒醒」（彻底静音并联动 Life Mesh 作息）。",
    BASIC_HABITS: "群聊识图、合并转发记录展开、防复读与更像真人的表达小习惯。",
    BASIC_CALENDAR: "与生命中枢 / 日程作息联动，避免在休息或忙碌时段打扰大家。",
    ADV_TRIGGERS: "@提及规则、唤醒词命令权限、指令过滤与群/用户屏蔽细节。",
    ADV_ATTENTION: "增强注意力、对话疲劳、回复密度、分时段系数与表情包衰减参数。",
    ADV_WAIT: "短时间内等待同一人或多人补发消息再一起回复的窗口细节参数。",
    ADV_PROACTIVE: "冷场发言的活跃度门槛、失败退避、重试与分时段概率系数。",
    ADV_POKE: "连戳上限、间隔、QQ 表情 ID 池、回复后戳延迟与戳过追踪参数。",
    ADV_BOT_DIALOGUE: "分段聚合宽限与上限、群对话保持时间、人类插话策略、死循环熔断阈值与冷却时长。",
    ADV_SHUTUP: "四组状态切换的回复文案模板、QQ 群昵称倒计时模板、刷新间隔与底层守卫优先级。",
    ADV_PROMPT: "自定义判断/回复/主动提示词、消息时间戳格式与输出内容过滤规则。",
    ADV_SYSTEM: "识图本地缓存、全局调试日志与管理员重置指令白名单。",
}

# 第一页固定顺序清单
BASIC_LAYOUT = {
    BASIC_GROUP: (
        "enable_group_chat",
        "enabled_groups",
        "wake_words_enabled",
        "wake_words_match_mode",
        "wake_words",
        "luoxi_use_llm",
        "decision_ai_provider_id",
        "initial_probability",
        "after_reply_probability",
        "max_context_messages",
        "enable_group_wait_window",
    ),
    BASIC_PROACTIVE: (
        "enable_proactive_chat",
        "proactive_enabled_groups",
        "proactive_silence_threshold",
        "proactive_probability",
        "proactive_cooldown_duration",
        "enable_proactive_ai_judge",
        "proactive_enable_quiet_time",
        "proactive_quiet_start",
        "proactive_quiet_end",
    ),
    BASIC_POKE: (
        "poke_gameplay_enabled",
        "poke_enabled_groups",
        "poke_antipoke_weight",
        "poke_face_weight",
        "poke_llm_weight",
        "poke_follow_probability",
        "poke_user_cooldown",
        "poke_group_cooldown",
        "enable_poke_after_reply",
    ),
    BASIC_BOT_DIALOGUE: (
        "bot_dialogue_enabled",
        "bot_dialogue_peer_bot_ids",
        "bot_dialogue_enable_private",
        "bot_dialogue_disable_segment_in_private",
        "bot_dialogue_enable_group",
        "bot_dialogue_bypass_gcp",
        "bot_dialogue_group_max_consecutive_turns",
        "bot_dialogue_group_cooldown_seconds",
        "bot_dialogue_aggregate_all_private",
        "bot_dialogue_debounce_seconds",
        "bot_dialogue_enable_autonomous_stop",
        "bot_dialogue_enable_loop_breaker",
    ),
    BASIC_SHUTUP: (
        "shutup_require_admin",
        "shutup_mute_commands",
        "shutup_unmute_commands",
        "shutup_sleep_commands",
        "shutup_wake_commands",
        "shutup_group_card_enabled",
    ),
    BASIC_HABITS: (
        "enable_image_processing",
        "image_to_text_provider_id",
        "enable_forward_message_parsing",
        "enable_welcome_message_parsing",
        "enable_duplicate_filter",
        "enable_typo_generator",
    ),
    BASIC_CALENDAR: (
        "calendar_integration.respect_availability",
    ),
}

BASIC_FIELD_SECTION = {path: sec for sec, paths in BASIC_LAYOUT.items() for path in paths}

# 彻底隐藏的内部/已清理/无需人工修改的字段
HIDDEN_PATHS = {
    "desktop_detected_env",
    "phase2_smoke_test",
    "phase2_image_smoke",
    "rss_smoke_test",
    "wake_smoke_test",
    "_luoxi_ui_version",
    "trigger_keywords",
    "private_image_to_text_provider_id",
    "judgment_reasoning_start_marker",
    "judgment_reasoning_end_marker",
}

LINE_LIST_FIELDS = {
    "enabled_groups",
    "proactive_enabled_groups",
    "poke_enabled_groups",
    "bot_dialogue_peer_bot_ids",
    "bot_dialogue_session_whitelist",
    "shutup_mute_commands",
    "shutup_unmute_commands",
    "shutup_sleep_commands",
    "shutup_wake_commands",
    "plugin_gcp_reset_allowed_user_ids",
    "plugin_gcp_reset_here_allowed_user_ids",
    "gcp_clear_image_cache_allowed_user_ids",
    "group_wait_window_merge_at_user_list",
    "humanize_interest_keywords",
    "blacklist_users",
    "blacklist_groups",
    "command_prefixes",
    "full_command_list",
    "command_prefix_match_list",
    "output_content_filter_rules",
    "save_content_filter_rules",
}

INT_LIST_FIELDS = {
    "poke_face_pool",
}

OPTION_LABELS = {
    "wake_words_match_mode": {
        "包含": "包含匹配（消息任意位置出现即触发）",
        "开头": "开头匹配（必须以唤醒词开头才触发）",
    },
    "bot_dialogue_group_human_interrupt_mode": {
        "keep_context": "保持连聊态（人类发言计入群上下文，不强行打断）",
        "pause_pair": "人类插话后暂停自动连聊（把话题让给群友）",
    },
    "poke_message_mode": {
        "bot_only": "仅处理戳机器人的消息",
        "all": "处理群内所有戳一戳",
        "ignore": "忽略所有戳一戳",
    },
    "image_to_text_scope": {
        "mention_only": "仅 @ 或触发唤醒词时识图（省费用）",
        "all": "通过概率筛选的群消息都识图",
    },
    "welcome_message_mode": {
        "skip_probability": "跳过概率筛选直接判断",
        "normal": "按普通消息走概率筛选",
        "parse_only": "仅记录入群不触发回复",
    },
    "group_wait_window_poke_mode": {
        "bypass": "独立处理，不影响等待窗口",
        "force_close": "立即结束等待窗口并处理",
    },
    "group_wait_window_at_mode": {
        "force_close": "立即结束等待并回复",
        "immediate": "跳过等待直接回复",
        "bypass": "旁路独立处理",
        "intercept": "也纳入等待窗口合并",
    },
    "group_wait_window_keyword_mode": {
        "intercept": "纳入等待窗口合并",
        "force_close": "立即结束等待并回复",
        "immediate": "跳过等待直接回复",
        "bypass": "旁路独立处理",
    },
}

LABELS = {
    "enable_group_chat": "启用群聊读空气",
    "enabled_groups": "生效的群号",
    "wake_words_enabled": "启用唤醒词与含义触发",
    "wake_words_match_mode": "唤醒词匹配方式",
    "wake_words": "唤醒词与含义列表",
    "wake_words_admin_only": "仅管理员可用 QQ 命令增删唤醒词",
    "luoxi_use_llm": "让 AI 读空气判断是否插话",
    "decision_ai_provider_id": "读空气判断模型",
    "initial_probability": "平时插话概率",
    "after_reply_probability": "刚聊完时的连续回复概率",
    "max_context_messages": "参考最近聊天条数",
    "enable_group_wait_window": "群友连发时短暂等待合并",
    "enable_proactive_chat": "启用群冷场主动说话",
    "proactive_enabled_groups": "允许主动说话的群号",
    "proactive_silence_threshold": "群安静多久后考虑开口（秒）",
    "proactive_probability": "主动开口概率",
    "proactive_cooldown_duration": "两次主动说话冷却（秒）",
    "enable_proactive_ai_judge": "开口前先让 AI 判断合不合适",
    "proactive_enable_quiet_time": "启用夜间免打扰",
    "proactive_quiet_start": "免打扰开始时间",
    "proactive_quiet_end": "免打扰结束时间",
    "poke_gameplay_enabled": "启用戳一戳互动玩法",
    "poke_enabled_groups": "允许戳一戳玩法的群号",
    "poke_antipoke_weight": "被戳回应权重：反戳对方",
    "poke_face_weight": "被戳回应权重：发 QQ 表情",
    "poke_llm_weight": "被戳回应权重：AI 正常回话",
    "poke_follow_probability": "别人互戳时随机跟戳概率",
    "poke_user_cooldown": "单人戳一戳冷却（秒）",
    "poke_group_cooldown": "同群戳一戳冷却（秒）",
    "enable_poke_after_reply": "回复消息后偶尔顺手戳对方",
    "bot_dialogue_enabled": "启用多机器人对话协调",
    "bot_dialogue_peer_bot_ids": "对端机器人 QQ 号列表",
    "bot_dialogue_enable_private": "启用私聊协同与防抖",
    "bot_dialogue_disable_segment_in_private": "双机器人私聊关闭分段（整条发送）",
    "bot_dialogue_enable_group": "启用群聊多机器人连聊",
    "bot_dialogue_bypass_gcp": "群内连聊期间绕过读空气拦截",
    "bot_dialogue_aggregate_all_private": "普通好友私聊也合并连发消息",
    "bot_dialogue_debounce_seconds": "连发消息防抖等待时长（秒）",
    "bot_dialogue_enable_autonomous_stop": "允许 AI 觉得聊完时自主停话",
    "bot_dialogue_enable_loop_breaker": "开启客套/复读死循环自动熔断",
    "bot_dialogue_session_whitelist": "额外私聊白名单会话（UMO）",
    "bot_dialogue_incomplete_grace_seconds": "末尾像没说完时的额外宽限（秒）",
    "bot_dialogue_max_wait_seconds": "单轮消息聚合最长等待上限（秒）",
    "bot_dialogue_max_fragments_per_turn": "单轮最多收拢消息条数",
    "bot_dialogue_processing_queue_timeout_seconds": "生成回复期间排队等待超时（秒）",
    "bot_dialogue_group_pair_ttl_seconds": "群聊自然连聊态保持时长（秒）",
    "bot_dialogue_group_human_interrupt_mode": "群内人类插话处理策略",
    "bot_dialogue_loop_break_threshold": "相似短句复读破环阈值（次）",
    "bot_dialogue_farewell_pingpong_limit": "连续纯告别/客套附和上限（轮）",
    "bot_dialogue_group_max_consecutive_turns": "群聊双机连续互聊轮次上限（0=不限）",
    "bot_dialogue_group_cooldown_seconds": "群聊触发上限/熔断后冷却时长（秒）",
    "bot_dialogue_max_consecutive_turns": "私聊双机连续互聊轮次上限（0=不限）",
    "bot_dialogue_loop_cooldown_seconds": "私聊触发熔断后的冷却时长（秒）",
    "bot_dialogue_priority": "入站协调处理器优先级",
    "bot_dialogue_debug_log": "输出多机器人协调详细日志",
    "shutup_require_admin": "仅管理员可用闭嘴/睡觉指令",
    "shutup_mute_commands": "闭嘴指令词",
    "shutup_unmute_commands": "恢复说话指令词",
    "shutup_sleep_commands": "睡觉（全静音）指令词",
    "shutup_wake_commands": "醒醒（解除休眠）指令词",
    "shutup_group_card_enabled": "启用群昵称状态倒计时显示",
    "shutup_mute_reply": "闭嘴时的回执文案",
    "shutup_unmute_reply": "恢复说话时的回执文案",
    "shutup_sleep_reply": "进入睡觉时的回执文案",
    "shutup_wake_reply": "醒来时的回执文案",
    "shutup_group_card_mute_template": "闭嘴时群昵称模板",
    "shutup_group_card_sleep_template": "睡觉时群昵称模板",
    "shutup_group_card_interval": "群昵称倒计时刷新间隔（秒）",
    "shutup_priority": "闭嘴/休眠守卫处理器优先级",
    "enable_image_processing": "群聊看懂图片",
    "image_to_text_provider_id": "群聊图片识别模型",
    "enable_forward_message_parsing": "解析合并转发聊天记录",
    "enable_welcome_message_parsing": "解析新成员入群提示",
    "enable_duplicate_filter": "拦截 AI 复读相同内容",
    "enable_typo_generator": "偶尔打错字更像真人",
    "calendar_integration.respect_availability": "主动消息遵守作息与免打扰",
    "enable_debug_log": "输出详细调试日志",
    "plugin_gcp_reset_here_allowed_user_ids": "「/互动 重置本群」额外授权 QQ",
    "plugin_gcp_reset_allowed_user_ids": "「/互动 重置全部」额外授权 QQ",
    "gcp_clear_image_cache_allowed_user_ids": "「/互动 清图缓存」额外授权 QQ",
}

NOTES = {
    "enable_group_chat": "群聊功能总开关；关闭后群聊读空气和群冷场主动说话都会停止。",
    "enabled_groups": "每行填一个群号；留空表示对所有群生效。",
    "wake_words_enabled": "消息命中下方唤醒词时会直接唤醒回复，并在填有含义时把词义临时告诉模型（也支持 QQ 命令 添加唤醒词 / 删除唤醒词 / 唤醒词列表）。",
    "wake_words_match_mode": "忽略英文字母大小写；多个词同时命中时自动按最长词优先。",
    "wake_words": "点击下方按钮增删词条。含义说明可留空（仅唤醒）；填写含义时会在本轮临时告诉 AI 这个称呼代表什么。",
    "wake_words_admin_only": "开启后只有 AstrBot 管理员能在 QQ 里用「添加唤醒词 / 删除唤醒词」修改词表。",
    "luoxi_use_llm": "开启后会先让判断模型读空气再决定要不要说话；关闭则只按概率、@ 和唤醒词决定。",
    "decision_ai_provider_id": "用于群聊读空气与主动预判断；留空跟随当前会话模型。与 AstrBot 插件弹窗双向同步。",
    "initial_probability": "范围 0～1（如 0.05 = 5%）。平时没被 @ 时的随机候选概率，越低越安静、越省额度。",
    "after_reply_probability": "范围 0～1（如 0.9 = 90%）。机器人刚发完言后的一段时间内更容易继续接话。",
    "max_context_messages": "每次判断和回复时参考最近多少条群聊消息，建议 40～80。",
    "enable_group_wait_window": "针对群聊普通群友：准备回复时短暂等待几秒，把同一人连发的几句话合并成一条再统一回复（双机器人消息会自动跳过避免重复等）。详细参数见「高级设置 → 群聊等待窗口与并发」。",
    "enable_proactive_chat": "群里安静一段时间后主动找话题聊两句（需先开启「启用群聊读空气」）。",
    "proactive_enabled_groups": "每行填一个群号；留空表示所有启用了读空气的群都可以主动找话题。",
    "proactive_silence_threshold": "群里连续多少秒没人说话后才开始考虑主动发言，例如 600 秒 = 10 分钟。",
    "proactive_probability": "范围 0～1（如 0.3 = 30%）。满足冷场条件时真正开口的概率。",
    "proactive_cooldown_duration": "主动发言后至少间隔多少秒才允许下一次尝试，例如 1800 秒 = 30 分钟。",
    "enable_proactive_ai_judge": "推荐开启：开口前先让判断模型看一眼群气氛，合适再发，避免尬聊。",
    "proactive_enable_quiet_time": "开启后在指定夜间时段不会主动在群里找话题。",
    "proactive_quiet_start": "24 小时制 HH:MM，例如 23:00。",
    "proactive_quiet_end": "24 小时制 HH:MM，例如 07:00。",
    "poke_gameplay_enabled": "开启后被戳时按下方三个权重随机反戳、发 QQ 表情或让 AI 回话；关闭则退回纯文本处理。",
    "poke_enabled_groups": "每行填一个群号；留空表示所有群都启用戳一戳互动玩法。",
    "poke_antipoke_weight": "相对权重（设为 0 则不反戳）。例如三个权重都填 10，表示各占 1/3 概率。",
    "poke_face_weight": "相对权重（设为 0 则不发 QQ 原生表情）。具体表情池与连发个数可在「高级设置 → 戳一戳细节参数」调整。",
    "poke_llm_weight": "相对权重（设为 0 则被戳时不会走 AI 回话）。",
    "poke_follow_probability": "范围 0～1（如 0.1 = 10%）。群里别人互戳时顺手跟戳一下被戳者的概率，0 表示关闭。",
    "poke_user_cooldown": "同一人连续戳机器人的冷却秒数，防止反复刷屏。",
    "poke_group_cooldown": "同一个群内全局响应戳一戳的最短间隔秒数。",
    "enable_poke_after_reply": "开启后，机器人在群里回复完别人消息时，会按小概率顺手戳一下对方。",
    "bot_dialogue_enabled": "总开关：控制双机器人（或多机器人）在私聊与群聊中的防抖聚合、连聊衔接与适时停话（也支持 /botchat 状态）。",
    "bot_dialogue_peer_bot_ids": "每行填一个对端机器人的 QQ 号（支持多个，不限特定机器人）。",
    "bot_dialogue_enable_private": "开启后对私聊收到的连发分段消息做防抖收拢与轮次排队，防止交叉插话。",
    "bot_dialogue_disable_segment_in_private": "推荐开启：与对端机器人私聊互发时整条发送不分段，从源头杜绝一句拆三段引发的连环回复雪崩；群聊仍正常分段。",
    "bot_dialogue_enable_group": "允许机器人在群聊中被对端 @ / 唤醒后进入自然连聊状态，边保留群聊分段边聚合对端气泡。",
    "bot_dialogue_bypass_gcp": "推荐开启：处于群聊双机连聊状态时跳过读空气概率与疲劳拦截，把是否继续聊交给主模型判断。",
    "bot_dialogue_aggregate_all_private": "开启后，连普通人类好友在私聊里连发好几句也会先等防抖合并成一条再统一回复（走 AstrBot 原生私聊链路）。",
    "bot_dialogue_debounce_seconds": "收到一条消息后等待多少秒看对方还有没有下一段（建议 2.5～4.0 秒）。",
    "bot_dialogue_enable_autonomous_stop": "开启后向主模型开放 finish_bot_dialogue 工具（仅对端机器人会话可见），聊完自动体面收尾并记住对方最后一句话。",
    "bot_dialogue_enable_loop_breaker": "极端情况下（连续复读或没完没了晚安/拜拜/嗯嗯乒乓）触发安全熔断静默兜底。",
    "bot_dialogue_session_whitelist": "可选：除 QQ 号外，额外按完整会话 UMO 识别的对端私聊会话（每行一个）。",
    "bot_dialogue_incomplete_grace_seconds": "若收到的最新片段末尾带逗号、省略号或连接词，额外多等这么多秒再合并放行。",
    "bot_dialogue_max_wait_seconds": "一轮连发最多等待这么多秒就必须放行，避免一直干等。",
    "bot_dialogue_max_fragments_per_turn": "单轮最多合并多少条分段气泡。",
    "bot_dialogue_processing_queue_timeout_seconds": "我方正在思考/发送期间，对端新发消息最长排队等待秒数。",
    "bot_dialogue_group_pair_ttl_seconds": "群聊连聊激活状态在双方安静多少秒后自动自然退回普通读空气模式。",
    "bot_dialogue_group_human_interrupt_mode": "双机在群里聊着天时，如果有人类群友插话该如何处理。",
    "bot_dialogue_loop_break_threshold": "连续出现几轮高度相似的短消息时触发复读破环。",
    "bot_dialogue_farewell_pingpong_limit": "连续多少轮纯告别或礼貌附和短句（如晚安/嗯嗯/好哒）时自动静默结束。",
    "bot_dialogue_group_max_consecutive_turns": "群聊中与对端机器人连续来回达到此次数后自动收尾并进入冷静期，防止双机刷屏；0 表示不设硬上限。",
    "bot_dialogue_group_cooldown_seconds": "群聊达到连聊上限或触发熔断后的冷却秒数（如 900 秒 = 15 分钟）；冷却期间对端消息仅记录群上下文不触发回复，不影响与人类群友正常聊天。",
    "bot_dialogue_max_consecutive_turns": "私聊中连续来回多少轮强制休息一次；0 表示私聊不设硬上限，完全交给模型自主决定。",
    "bot_dialogue_loop_cooldown_seconds": "私聊触发熔断后的冷静时长（秒）；期间若对方抛出明显新话题会自动破冰恢复。",
    "bot_dialogue_priority": "入站消息聚合钩子的优先级，默认 5000，一般无需改动。",
    "bot_dialogue_debug_log": "开启后在容器日志输出聚合、放行、静默停话等调试信息。",
    "shutup_require_admin": "关闭时群里所有人都可以用「闭嘴 / 说话 / 睡觉 / 醒醒」控制本会话；开启后仅 AstrBot 管理员可操作。",
    "shutup_mute_commands": "每行填一个词（无需加命令前缀，可带时长如「闭嘴 10m」或「闭嘴 1.5」）。闭嘴后仅停止 AI 回复，仍保留上下文和普通插件指令。",
    "shutup_unmute_commands": "每行填一个词，用于解除闭嘴状态，四组指令之间不可重名。",
    "shutup_sleep_commands": "每行填一个词（可带时长如「睡觉 2h」）。睡觉后会彻底静音、取消进行中的回复，并同步 Life Mesh 边界与作息。",
    "shutup_wake_commands": "每行填一个词，用于解除睡觉休眠状态，四组指令之间不可重名。",
    "shutup_group_card_enabled": "开启后在 QQ 群里进入闭嘴/睡觉时自动在机器人群名片加上状态倒计时，解除后自动恢复原名片。",
    "shutup_mute_reply": "留空则静默不发回执。支持占位符 {duration}（时长/永久）和 {seconds}（秒数）。",
    "shutup_unmute_reply": "留空则静默不发回执。支持占位符 {duration}（此前已持续时长）和 {seconds}。",
    "shutup_sleep_reply": "留空则静默不发回执。支持占位符 {duration}（时长/永久）和 {seconds}。",
    "shutup_wake_reply": "留空则静默不发回执。支持占位符 {duration}（此前已持续时长）和 {seconds}。",
    "shutup_group_card_mute_template": "支持 {original_name}、{duration}、{remaining}、{status}。",
    "shutup_group_card_sleep_template": "睡觉优先于闭嘴显示。支持 {original_name}、{duration}、{remaining}、{status}。",
    "shutup_group_card_interval": "定时刷新群名片剩余倒计时的间隔（10～3600 秒）。",
    "shutup_priority": "默认 10000，确保先于多机器人协调和普通群聊逻辑执行，一般无需修改。",
    "enable_image_processing": "允许识别群聊消息里的图片和引用图片内容，让纯文本主模型也能看懂群友发的图。",
    "image_to_text_provider_id": "群聊识图使用的模型；留空则不单独调用识图模型。与 AstrBot 插件弹窗双向同步。",
    "enable_forward_message_parsing": "收到 QQ 合并转发的聊天记录时，自动展开成文字给 AI 阅读。",
    "enable_welcome_message_parsing": "新群友进群时解析入群事件，让机器人知道有新人来了。",
    "enable_duplicate_filter": "自动拦截 AI 近期已经说过一遍的重复回复，避免复读机。",
    "enable_typo_generator": "极小概率模拟真人手滑打错字并修正，增强聊天活人感。",
    "calendar_integration.respect_availability": "在角色深睡、专注或社交电量过低时，暂停主动找话题打扰。",
    "plugin_gcp_reset_here_allowed_user_ids": "AstrBot 管理员默认有权限；留空表示仅管理员可用，填写 QQ 号（每行一个）可额外放行非管理员。",
    "plugin_gcp_reset_allowed_user_ids": "AstrBot 管理员默认有权限；留空表示仅管理员可用，填写 QQ 号（每行一个）可额外放行非管理员。",
    "gcp_clear_image_cache_allowed_user_ids": "AstrBot 管理员默认有权限；留空表示仅管理员可用，填写 QQ 号（每行一个）可额外放行非管理员。",
}

DEPENDENCIES = {
    "enable_proactive_chat": "enable_group_chat",
    "proactive_quiet_start": "proactive_enable_quiet_time",
    "proactive_quiet_end": "proactive_enable_quiet_time",
    "proactive_transition_minutes": "proactive_enable_quiet_time",
    "wake_words_match_mode": "wake_words_enabled",
    "wake_words": "wake_words_enabled",
    "wake_words_admin_only": "wake_words_enabled",
    "bot_dialogue_disable_segment_in_private": "bot_dialogue_enable_private",
    "bot_dialogue_aggregate_all_private": "bot_dialogue_enable_private",
    "bot_dialogue_bypass_gcp": "bot_dialogue_enable_group",
    "bot_dialogue_group_max_consecutive_turns": "bot_dialogue_enable_group",
    "bot_dialogue_group_cooldown_seconds": "bot_dialogue_enable_group",
    "bot_dialogue_group_pair_ttl_seconds": "bot_dialogue_enable_group",
    "bot_dialogue_group_human_interrupt_mode": "bot_dialogue_enable_group",
    "bot_dialogue_loop_break_threshold": "bot_dialogue_enable_loop_breaker",
    "bot_dialogue_farewell_pingpong_limit": "bot_dialogue_enable_loop_breaker",
    "bot_dialogue_loop_cooldown_seconds": "bot_dialogue_enable_loop_breaker",
    "shutup_group_card_mute_template": "shutup_group_card_enabled",
    "shutup_group_card_sleep_template": "shutup_group_card_enabled",
    "shutup_group_card_interval": "shutup_group_card_enabled",
    "image_to_text_provider_id": "enable_image_processing",
    "output_content_filter_rules": "enable_output_content_filter",
    "save_content_filter_rules": "enable_save_content_filter",
    "command_prefixes": "enable_command_filter",
    "full_command_list": "enable_full_command_detection",
    "command_prefix_match_list": "enable_command_prefix_match",
    "poke_after_reply_probability": "enable_poke_after_reply",
    "poke_after_reply_delay": "enable_poke_after_reply",
    "poke_trace_max_tracked_users": "enable_poke_trace_prompt",
    "poke_trace_ttl_seconds": "enable_poke_trace_prompt",
    "poke_antipoke_weight": "poke_gameplay_enabled",
    "poke_antipoke_max_times": "poke_gameplay_enabled",
    "poke_face_weight": "poke_gameplay_enabled",
    "poke_face_pool": "poke_gameplay_enabled",
    "poke_face_max_copy_count": "poke_gameplay_enabled",
    "poke_llm_weight": "poke_gameplay_enabled",
    "poke_follow_probability": "poke_gameplay_enabled",
    "poke_user_cooldown": "poke_gameplay_enabled",
    "poke_group_cooldown": "poke_gameplay_enabled",
    "duplicate_filter_check_count": "enable_duplicate_filter",
    "enable_duplicate_time_limit": "enable_duplicate_filter",
    "duplicate_filter_time_limit": "enable_duplicate_filter",
}

PREFIX_SWITCHES = (
    ("bot_dialogue_", "bot_dialogue_enabled"),
    ("image_to_text_", "enable_image_processing"),
    ("proactive_ai_judge_", "enable_proactive_ai_judge"),
    ("proactive_time_", "enable_dynamic_proactive_probability"),
    ("reply_time_", "enable_dynamic_reply_probability"),
    ("reply_density_", "enable_reply_density_limit"),
    ("typo_", "enable_typo_generator"),
    ("humanize_", "enable_humanize_mode"),
    ("fatigue_", "enable_conversation_fatigue"),
    ("group_wait_window_", "enable_group_wait_window"),
)

_NOISE_PREFIX_RE = re.compile(
    r"^(?:[\U0001F300-\U0001FAFF\u2600-\u27BF\uFE0F\u200D]+\s*|【[^】]*?(?:新增|增强|v\d[^】]*)】\s*)+",
    re.IGNORECASE,
)


def clean_label(path: str, raw_desc: str) -> str:
    if path in LABELS:
        return LABELS[path]
    text = str(raw_desc or path).strip()
    cleaned = _NOISE_PREFIX_RE.sub("", text).strip()
    return cleaned or text


def clean_hint(path: str, raw_hint: str) -> str:
    if path in NOTES:
        return NOTES[path]
    return str(raw_hint or "").strip()


def widget_kind(path: str, field_type: str, special: str | None = None, options=None) -> str:
    if path == "wake_words":
        return "wake_words"
    if special and "provider" in str(special):
        return "provider"
    if options:
        return "select"
    if field_type == "bool":
        return "toggle"
    if field_type == "list":
        if path in INT_LIST_FIELDS:
            return "int_list"
        if path in LINE_LIST_FIELDS:
            return "lines"
        return "json"
    if field_type == "object":
        return "json"
    if field_type == "text":
        return "textarea"
    if field_type in ("int", "float"):
        return "number"
    return "text"


def locate(path: str):
    """返回 (page, section)，若返回 None 则不在设置页显示。"""
    top = path.split(".", 1)[0]
    if (
        path in HIDDEN_PATHS
        or is_removed_key(top)
        or "section_header" in path
        or path.startswith(("_luoxi_autonomy.", "private_wake.", "limits."))
    ):
        return None
    if path in BASIC_FIELD_SECTION:
        return PAGE_BASIC, BASIC_FIELD_SECTION[path]
    if path.startswith("shutup_"):
        return PAGE_ADVANCED, ADV_SHUTUP
    if path.startswith("bot_dialogue_"):
        return PAGE_ADVANCED, ADV_BOT_DIALOGUE
    if path.startswith("poke_") or path in ("enable_poke_after_reply", "enable_poke_trace_prompt"):
        return PAGE_ADVANCED, ADV_POKE
    if "proactive" in path or path.startswith(("score_", "complaint_", "interaction_score_", "enable_complaint")):
        return PAGE_ADVANCED, ADV_PROACTIVE
    if any(word in path for word in ("group_wait_window", "concurrent", "smart_concurrent", "smart_batch")):
        return PAGE_ADVANCED, ADV_WAIT
    if any(word in path for word in ("attention", "mood", "fatigue", "frequency", "density", "probability", "emoji", "humanize", "reply_time")):
        return PAGE_ADVANCED, ADV_ATTENTION
    if any(word in path for word in ("prompt", "timestamp", "sender_info", "content_filter", "tools_reminder", "reasoning", "context", "storage", "reply_timeout", "reply_generation")):
        return PAGE_ADVANCED, ADV_PROMPT
    if any(word in path for word in ("image", "debug", "allowed_user_ids", "cache")):
        return PAGE_ADVANCED, ADV_SYSTEM
    return PAGE_ADVANCED, ADV_TRIGGERS


def dependencies(path: str, page: str, section: str):
    keys = []
    if section in (BASIC_GROUP, ADV_TRIGGERS, ADV_ATTENTION, ADV_WAIT) and path not in (
        "enable_group_chat",
        "decision_ai_provider_id",
        "wake_words_enabled",
        "wake_words_match_mode",
        "wake_words",
        "wake_words_admin_only",
    ):
        keys.append("enable_group_chat")
    if section in (BASIC_PROACTIVE, ADV_PROACTIVE) and path != "enable_proactive_chat":
        keys.append("enable_proactive_chat")
        keys.append("enable_group_chat")
    if path in DEPENDENCIES:
        keys.append(DEPENDENCIES[path])
    keys += [switch for prefix, switch in PREFIX_SWITCHES if path.startswith(prefix) and path != switch]
    return list(dict.fromkeys(k for k in keys if k != path))


def conflicts(get, changed):
    def require(keys, condition, message):
        if changed.intersection(keys) and not condition:
            raise ValueError(message)

    for low, high, label in (
        ("frequency_min_probability", "frequency_max_probability", "频率调节概率"),
        ("probability_min_limit", "probability_max_limit", "回复概率限制"),
        ("proactive_time_min_factor", "proactive_time_max_factor", "主动时段系数"),
        ("reply_time_min_factor", "reply_time_max_factor", "回复时段系数"),
        ("interaction_score_min", "interaction_score_max", "互动分数"),
        ("typo_min_count", "typo_max_count", "错字数量"),
        ("bot_dialogue_debounce_seconds", "bot_dialogue_max_wait_seconds", "防抖等待与最长等待上限"),
    ):
        if changed.intersection((low, high)):
            require((low, high), get(low) <= get(high), label + "的最小值不能超过最大值。")

    fatigue = ("fatigue_threshold_light", "fatigue_threshold_medium", "fatigue_threshold_heavy")
    if changed.intersection(fatigue):
        low, middle, high = map(get, fatigue)
        require(fatigue, low < middle < high, "对话疲劳的轻度、中度、重度阈值必须依次增大。")

    for key in ("proactive_quiet_start", "proactive_quiet_end"):
        if key in changed and not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", str(get(key) or "")):
            raise ValueError("群主动免打扰时间须为 24 小时制 HH:MM（例如 23:00）。")

    if "enable_proactive_chat" in changed and get("enable_proactive_chat") and not get("enable_group_chat"):
        raise ValueError("请先在「基础设置 → 群聊读空气」启用群聊读空气，再开启群冷场主动说话。")

    shutup_cmd_keys = (
        "shutup_mute_commands",
        "shutup_unmute_commands",
        "shutup_sleep_commands",
        "shutup_wake_commands",
    )
    if changed.intersection(shutup_cmd_keys):
        validate_shutup_command_lists(
            get("shutup_mute_commands"),
            get("shutup_unmute_commands"),
            get("shutup_sleep_commands"),
            get("shutup_wake_commands"),
        )
