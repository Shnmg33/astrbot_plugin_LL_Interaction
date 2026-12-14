"""可逆双层会话守卫（闭嘴仅关闭 LLM 通道且保留上下文；睡觉彻底静音并取消进行中任务）。"""
from __future__ import annotations

import asyncio
from contextlib import aclosing
import contextvars
import functools
import inspect
import json
import sys
import weakref

from astrbot.api import logger

from .tiers import canonical

SCOPE = contextvars.ContextVar("hub_shutup_activity_scope", default=None)
LLM_SCOPE = contextvars.ContextVar("hub_shutup_llm_channel_scope", default=None)
# 仅允许控制回执发送一条消息，子任务绝不继承该令牌。
ACK = contextvars.ContextVar("hub_shutup_control_ack", default=None)


class SleepingSession(RuntimeError):
    pass


class LLMChannelMuted(RuntimeError):
    pass


class RuntimeGuards:
    def __init__(self, controller):
        self.ctrl = controller
        self.active = True
        self.patches: list[tuple] = []
        self.tasks: dict[str, weakref.WeakSet] = {}
        self.known: set[str] = set()
        self.installed: set = set()
        self.watchdog = None
        self.loop = None
        self.previous_factory = None
        self.factory = None

    def patch(self, owner, name: str, value) -> None:
        previous = inspect.getattr_static(owner, name)
        had_own = name in vars(owner)
        self.patches.append((owner, name, previous, value, had_own))
        setattr(owner, name, value)

    def track(self, scope, task) -> None:
        if not scope or task is None:
            return
        scope = canonical(scope)
        self.known.add(scope)
        bucket = self.tasks.setdefault(scope, weakref.WeakSet())
        bucket.add(task)

    def cancel(self, scope: str, exclude=None) -> None:
        for task in tuple(self.tasks.get(canonical(scope), ())):
            if task is not exclude and not task.done():
                task.cancel("当前会话已休眠")

    def sleeping(self, scope) -> bool:
        return self.active and bool(scope) and self.ctrl.is_sleeping(canonical(scope))

    def llm_muted(self, scope) -> bool:
        return self.active and bool(scope) and self.ctrl.is_silenced(canonical(scope))

    @staticmethod
    def model_message(message) -> bool:
        if getattr(message, "_shutup_llm_scope", None):
            return True
        check = getattr(message, "is_model_result", None)
        return bool(check and check())

    def blocked(self, scope, message=None) -> bool:
        if not self.active or not scope:
            return False
        key = canonical(scope)
        ack = ACK.get()
        if ack == (key, asyncio.current_task()):
            return False
        if self.sleeping(SCOPE.get()) or self.sleeping(key):
            return True
        origin = LLM_SCOPE.get()
        return self.llm_muted(origin) or ((origin or self.model_message(message)) and self.llm_muted(key))

    async def keep_muted_context(self, event) -> None:
        """闭嘴期间静默保留对话上下文，不触发模型回复。"""
        if event.get_extra("_shutup_context_saved"):
            return
        manager = getattr(self.ctrl.context, "conversation_manager", None)
        if manager is None:
            return
        text = getattr(event.message_obj, "message_str", None) or event.get_message_str()
        media = [
            type(c).__name__
            for c in event.get_messages()
            if type(c).__name__ in ("Image", "Video", "Record", "File")
        ]
        if media:
            text = (text or "") + "\n" + " ".join("[收到" + kind + "]" for kind in media)
        if not text or not text.strip():
            return
        from astrbot.core.utils.session_lock import session_lock_manager

        scope = event.unified_msg_origin
        async with session_lock_manager.acquire_lock(scope):
            cid = await manager.get_curr_conversation_id(scope)
            if not cid:
                cid = await manager.new_conversation(scope, platform_id=event.get_platform_id())
            conv = await manager.get_conversation(scope, cid)
            if conv is None:
                return
            history = json.loads(conv.history or "[]")
            history.append({"role": "user", "content": [{"type": "text", "text": text}]})
            await manager.update_conversation(scope, cid, history=history)
            event.set_extra("_shutup_context_saved", True)

    async def run(self, scope: str, callback):
        key = canonical(scope)
        if self.sleeping(key):
            return None
        token = SCOPE.set(key)
        task = asyncio.current_task()
        already_tracked = task in self.tasks.get(key, ())
        self.track(key, task)
        try:
            return await callback()
        finally:
            if not already_tracked:
                self.tasks.get(key, set()).discard(task)
            SCOPE.reset(token)

    async def isolated(self, scope: str, callback):
        if self.sleeping(scope):
            return None
        task = asyncio.create_task(self.run(scope, callback), name="hub-shutup-scoped-job")
        self.track(scope, task)
        try:
            return await task
        except asyncio.CancelledError:
            if asyncio.current_task().cancelling():
                raise
            return None

    def install_pipeline(self) -> None:
        from astrbot.core.pipeline.scheduler import PipelineScheduler

        if PipelineScheduler.execute is getattr(self, "pipeline_wrapper", None):
            return
        original = PipelineScheduler.execute

        @functools.wraps(original)
        async def execute(scheduler, event):
            if not self.active:
                return await original(scheduler, event)
            if not await self.ctrl.allowed(event):
                return await original(scheduler, event)
            scope = event.unified_msg_origin
            if await self.ctrl.handle_control_event(event):
                event.cleanup_temporary_local_files()
                return
            if self.sleeping(scope):
                event.stop_event()
                event.should_call_llm(False)
                event.cleanup_temporary_local_files()
                return
            return await self.run(scope, lambda: original(scheduler, event))

        self.patch(PipelineScheduler, "execute", execute)
        self.pipeline_wrapper = execute

    def install(self) -> None:
        from astrbot.core.star.context import Context

        self.install_pipeline()
        original_send = Context.send_message

        @functools.wraps(original_send)
        async def send(context, session, message_chain, *args, **kwargs):
            if self.blocked(str(session), message_chain):
                return False
            token = LLM_SCOPE.set(canonical(str(session))) if self.model_message(message_chain) else None
            try:
                return await original_send(context, session, message_chain, *args, **kwargs)
            finally:
                if token is not None:
                    LLM_SCOPE.reset(token)

        self.patch(Context, "send_message", send)
        self.install_context_sender()
        old_llm = Context.llm_generate

        async def llm(context, *args, **kwargs):
            target = kwargs.get("session_id") or kwargs.get("umo")
            if self.sleeping(SCOPE.get()) or self.sleeping(target):
                raise SleepingSession("当前会话休眠，模型未调用")
            if self.llm_muted(LLM_SCOPE.get()):
                raise LLMChannelMuted("当前会话的LLM通道已关闭")
            return await old_llm(context, *args, **kwargs)

        self.patch(Context, "llm_generate", llm)
        self.install_events()
        self.install_llm_channel()
        self.install_message_metadata()
        self.install_task_factory()
        self.install_platforms()
        self.install_tools()
        self.install_background()
        self.watchdog = asyncio.create_task(self.watch(), name="hub-shutup-sleep-guard")
        logger.info("[互动中枢:shutup] 原生两层会话守卫已安装（闭嘴仅关闭 LLM 通道，睡觉全拦截）")

    def install_message_metadata(self) -> None:
        from astrbot.core.message.message_event_result import MessageChain

        old = MessageChain.derive

        def derive(message, *args, **kwargs):
            result = old(message, *args, **kwargs)
            if self.model_message(message):
                result._shutup_llm_scope = getattr(message, "_shutup_llm_scope", None) or LLM_SCOPE.get() or True
            return result

        self.patch(MessageChain, "derive", derive)

    def install_llm_channel(self) -> None:
        from astrbot.core.pipeline.process_stage.stage import AgentRequestSubStage

        original = AgentRequestSubStage.process

        @functools.wraps(original)
        async def process(stage, event, *args, **kwargs):
            scope = event.unified_msg_origin
            if self.sleeping(scope):
                return
            if self.llm_muted(scope):
                await self.keep_muted_context(event)
                event.should_call_llm(False)
                return
            token = LLM_SCOPE.set(canonical(scope))
            try:
                async with aclosing(original(stage, event, *args, **kwargs)) as generator:
                    async for item in generator:
                        result = event.get_result()
                        if self.model_message(result):
                            result._shutup_llm_scope = canonical(scope)
                        if self.llm_muted(scope) and self.model_message(result):
                            event.clear_result()
                            return
                        LLM_SCOPE.reset(token)
                        token = None
                        try:
                            yield item
                        finally:
                            token = LLM_SCOPE.set(canonical(scope))
            finally:
                if token is not None:
                    LLM_SCOPE.reset(token)

        self.patch(AgentRequestSubStage, "process", process)
        self.install_provider_guards()

    def install_provider_guards(self) -> None:
        from astrbot.core.provider.provider import Provider

        queue = list(Provider.__subclasses__())
        while queue:
            cls = queue.pop()
            queue.extend(cls.__subclasses__())
            for name in ("text_chat", "text_chat_stream"):
                if name not in cls.__dict__ or ("provider", cls, name) in self.installed:
                    continue
                self.installed.add(("provider", cls, name))
                old = getattr(cls, name)
                if inspect.isasyncgenfunction(old):
                    @functools.wraps(old)
                    async def stream(provider, *args, _old=old, **kwargs):
                        if self.llm_muted(LLM_SCOPE.get()):
                            return
                        async with aclosing(_old(provider, *args, **kwargs)) as generator:
                            async for item in generator:
                                if self.llm_muted(LLM_SCOPE.get()):
                                    return
                                yield item

                    self.patch(cls, name, stream)
                else:
                    @functools.wraps(old)
                    async def chat(provider, *args, _old=old, **kwargs):
                        if self.llm_muted(LLM_SCOPE.get()):
                            raise LLMChannelMuted("当前会话的LLM通道已关闭")
                        return await _old(provider, *args, **kwargs)

                    self.patch(cls, name, chat)

    def install_task_factory(self) -> None:
        loop = asyncio.get_running_loop()
        self.loop, self.previous_factory = loop, loop.get_task_factory()

        def factory(loop, coro, **kwargs):
            if self.previous_factory:
                task = self.previous_factory(loop, coro, **kwargs)
            else:
                task = asyncio.Task(coro, loop=loop, **kwargs)
            ctx = kwargs.get("context")
            scope = ctx.get(SCOPE) if ctx is not None else SCOPE.get()
            if self.active:
                self.track(scope, task)
                if self.sleeping(scope):
                    task.cancel("会话休眠，禁止新活动")
            return task

        self.factory = factory
        loop.set_task_factory(factory)

    def install_context_sender(self) -> None:
        context = self.ctrl.context
        if context.send_message is getattr(self, "context_sender", None):
            return
        old = context.send_message

        async def send(session, message, *args, **kwargs):
            if self.blocked(str(session), message):
                return False
            return await old(session, message, *args, **kwargs)

        self.patch(context, "send_message", send)
        self.context_sender = send

    def install_platforms(self) -> None:
        pm = getattr(self.ctrl.context, "platform_manager", None)
        if pm is None:
            return
        for platform in getattr(pm, "platform_insts", ()) or ():
            pid = platform.meta().id
            if id(platform) in self.installed:
                continue
            self.installed.add(id(platform))
            old = platform.send_by_session

            async def send_by_session(session, message, *args, _old=old, **kwargs):
                if self.blocked(str(session), message):
                    return False
                token = LLM_SCOPE.set(canonical(str(session))) if self.model_message(message) else None
                try:
                    return await _old(session, message, *args, **kwargs)
                finally:
                    if token is not None:
                        LLM_SCOPE.reset(token)

            self.patch(platform, "send_by_session", send_by_session)
            bot = getattr(platform, "bot", None)
            if platform.meta().name != "aiocqhttp" or bot is None:
                continue
            old_action = bot.call_action

            async def action(action, _old=old_action, _pid=pid, **params):
                scope = self.api_scope(_pid, params) or SCOPE.get()
                if self.active:
                    if (self.sleeping(scope) or self.sleeping(SCOPE.get())) and not self.acknowledging(scope):
                        raise SleepingSession("当前会话休眠，已阻止 OneBot 活动")
                    if self.is_message_action(action) and self.blocked(scope):
                        raise RuntimeError("当前会话LLM通道已关闭，AI消息未发送")
                return await _old(action=action, **params)

            self.patch(bot, "call_action", action)

    def install_events(self) -> None:
        from astrbot.core.platform.astr_message_event import AstrMessageEvent

        pending = [AstrMessageEvent]
        while pending:
            cls = pending.pop()
            pending.extend(cls.__subclasses__())
            for name in ("send", "send_typing"):
                if name not in cls.__dict__ or (cls, name) in self.installed:
                    continue
                self.installed.add((cls, name))
                original = getattr(cls, name)

                async def send(event, *args, _old=original, **kwargs):
                    message = args[0] if args else kwargs.get("message")
                    if self.blocked(event.unified_msg_origin, message):
                        return False
                    token = (
                        LLM_SCOPE.set(canonical(event.unified_msg_origin))
                        if self.model_message(message)
                        else None
                    )
                    try:
                        return await _old(event, *args, **kwargs)
                    finally:
                        if token is not None:
                            LLM_SCOPE.reset(token)

                self.patch(cls, name, send)

    def acknowledging(self, scope) -> bool:
        return ACK.get() == (canonical(scope), asyncio.current_task())

    @staticmethod
    def api_scope(pid: str, params: dict) -> str | None:
        event = params.get("event")
        data = dict(event) if isinstance(event, dict) else {}
        data.update(params)
        if data.get("group_id"):
            return f"{pid}:GroupMessage:{data['group_id']}"
        if data.get("user_id"):
            return f"{pid}:FriendMessage:{data['user_id']}"
        return None

    @staticmethod
    def is_message_action(action: str) -> bool:
        return action.startswith(("send_", "upload_group_file", "upload_private_file"))

    def install_tools(self) -> None:
        try:
            from astrbot.core.astr_agent_runtime.tool_executor import FunctionToolExecutor
        except ImportError:
            from astrbot.core.astr_agent_tool_exec import FunctionToolExecutor

        original = FunctionToolExecutor.execute

        async def execute(tool, run_context, **kwargs):
            ctx = getattr(run_context, "context", None)
            event = getattr(ctx, "event", None)
            scope = getattr(event, "unified_msg_origin", None) or SCOPE.get()
            if self.sleeping(scope):
                raise SleepingSession("当前会话休眠，工具未执行")
            module = getattr(tool, "handler_module_path", "") or ""
            plugin_tool = module.startswith(("data.plugins.", "astrbot_plugin_", "plugins."))
            token = LLM_SCOPE.set(None) if plugin_tool else None
            try:
                async with aclosing(original(tool, run_context, **kwargs)) as stream:
                    async for result in stream:
                        if self.sleeping(scope):
                            raise SleepingSession("当前会话已休眠")
                        if token is not None:
                            LLM_SCOPE.reset(token)
                            token = None
                        try:
                            yield result
                        finally:
                            if plugin_tool:
                                token = LLM_SCOPE.set(None)
            finally:
                if token is not None:
                    LLM_SCOPE.reset(token)

        self.patch(FunctionToolExecutor, "execute", staticmethod(execute))

    def from_chat_key(self, key: str) -> str | None:
        text = str(key)
        if ":" in text:
            pid, kind, ident = text.split(":", 2)
        else:
            pid, kind, ident = text.rsplit("_", 2)
        kind = {"group": "GroupMessage", "private": "FriendMessage"}.get(kind, kind)
        pm = getattr(self.ctrl.context, "platform_manager", None)
        platforms = getattr(pm, "platform_insts", ()) or ()
        exact = [p for p in platforms if p.meta().id == pid]
        matches = exact or [p for p in platforms if p.meta().name == pid]
        return f"{matches[0].meta().id}:{kind}:{ident}" if len(matches) == 1 else None

    def install_background(self) -> None:
        """原生接管宿主的群冷场主动发言调度（不再对 _check_ai_decision 或已删除的 autonomy 打补丁）。"""
        host = self.ctrl.host
        if host is None:
            return
        module = sys.modules.get(type(host).__module__)
        manager = getattr(module, "ProactiveChatManager", None)
        if manager is not None and ("group", id(manager)) not in self.installed:
            self.installed.add(("group", id(manager)))
            old_trigger = manager.trigger_proactive_chat

            async def trigger(cls, context, config, plugin_instance, chat_key, _old=old_trigger):
                scope = self.from_chat_key(chat_key)
                if scope:
                    if self.llm_muted(scope):
                        return None

                    async def run():
                        token = LLM_SCOPE.set(canonical(scope))
                        try:
                            return await _old(context, config, plugin_instance, chat_key)
                        finally:
                            LLM_SCOPE.reset(token)

                    return await self.isolated(scope, run)
                return await _old(context, config, plugin_instance, chat_key)

            self.patch(manager, "trigger_proactive_chat", classmethod(trigger))
            logger.info("[互动中枢:shutup] 已接管群冷场主动消息的会话闭嘴/休眠检查")

    async def watch(self) -> None:
        while self.active:
            self.install_pipeline()
            self.install_context_sender()
            self.install_events()
            self.install_provider_guards()
            self.install_platforms()
            self.install_background()
            for scope in tuple(self.tasks):
                if self.sleeping(scope):
                    self.cancel(scope, asyncio.current_task())
                if not self.tasks[scope]:
                    self.tasks.pop(scope, None)
            await asyncio.sleep(1)

    async def close(self) -> None:
        self.active = False
        if self.watchdog:
            self.watchdog.cancel()
            await asyncio.gather(self.watchdog, return_exceptions=True)
        if self.loop is not None and self.loop.get_task_factory() is self.factory:
            self.loop.set_task_factory(self.previous_factory)
        for owner, name, old, ours, had_own in reversed(self.patches):
            if inspect.getattr_static(owner, name) is ours:
                if had_own:
                    setattr(owner, name, old)
                else:
                    delattr(owner, name)
