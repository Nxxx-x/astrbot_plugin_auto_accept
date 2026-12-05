"""OneBot 自动同意插件。

插件载入后立即生效，无需任何配置：

1. 自动同意别人加机器人为好友的请求；
2. 自动同意别人把机器人拉进群的邀请。

实现方式：直接向 aiocqhttp(OneBot v11) 适配器的 CQHttp 实例订阅 ``request``
事件，收到请求后调用 ``set_friend_add_request`` / ``set_group_add_request``
完成同意。
"""

from __future__ import annotations

import asyncio
from contextlib import suppress
from typing import Any

from astrbot.api import logger
from astrbot.api.event import filter
from astrbot.api.star import Context, Star

ADAPTER_NAME = "aiocqhttp"
"""OneBot v11 适配器在 AstrBot 中的名称。"""

WATCH_INTERVAL = 5
"""平台巡检间隔（秒），用于覆盖平台热重载后重新挂载监听。"""


class AutoAcceptPlugin(Star):
    """自动同意好友请求与群邀请。"""

    def __init__(self, context: Context) -> None:
        super().__init__(context)
        # bot 对象 -> (bot, 处理函数)，保留强引用避免 id 复用
        self._hooked: dict[int, tuple[Any, Any]] = {}
        self._watch_task: asyncio.Task[None] | None = None

        # 插件热重载时平台上可能已经存在，先挂一次
        self._sync_platforms()

        try:
            self._watch_task = asyncio.create_task(
                self._watch_platforms(), name="auto_accept_watcher"
            )
        except RuntimeError:
            # 没有事件循环时（极少见）交给 on_astrbot_loaded 兜底
            logger.debug("自动同意插件：事件循环尚未就绪，稍后再挂载监听。")

    @filter.on_astrbot_loaded()
    async def _on_astrbot_loaded(self) -> None:
        """AstrBot 启动完成后补挂一次，覆盖启动时已加载的平台。"""
        self._sync_platforms()

    def _sync_platforms(self) -> None:
        """为所有已加载的 OneBot 适配器挂载请求事件监听。"""
        platform_manager = getattr(self.context, "platform_manager", None)
        if platform_manager is None:
            return

        for inst in platform_manager.get_insts():
            try:
                adapter_name = inst.meta().name
            except Exception as exc:  # noqa: BLE001 - 适配器状态不可控
                logger.debug(f"自动同意插件：读取平台信息失败：{exc}")
                continue
            if adapter_name != ADAPTER_NAME:
                continue

            bot = getattr(inst, "bot", None)
            if bot is None or id(bot) in self._hooked:
                continue

            handler = self._build_handler(bot)
            try:
                bot.subscribe("request", handler)
            except Exception:  # noqa: BLE001 - 第三方库异常类型不固定
                logger.exception("自动同意插件：挂载 OneBot 请求事件失败。")
                continue

            self._hooked[id(bot)] = (bot, handler)
            logger.info("自动同意插件：已接管 OneBot 好友请求与群邀请。")

    async def _watch_platforms(self) -> None:
        """定期巡检平台列表，适配平台热重载。"""
        while True:
            await asyncio.sleep(WATCH_INTERVAL)
            try:
                self._sync_platforms()
            except Exception:  # noqa: BLE001 - 巡检不能中断
                logger.exception("自动同意插件：巡检平台时出错。")

    def _build_handler(self, bot: Any) -> Any:
        async def _on_request(event: Any) -> None:
            await self._dispatch(bot, event)

        return _on_request

    async def _dispatch(self, bot: Any, event: Any) -> None:
        """按请求类型分发处理。"""
        if event.get("post_type") != "request":
            return

        request_type = event.get("request_type")
        if request_type == "friend":
            await self._approve_friend(bot, event)
        elif request_type == "group" and event.get("sub_type") == "invite":
            await self._approve_group_invite(bot, event)

    async def _approve_friend(self, bot: Any, event: Any) -> None:
        """同意好友请求。"""
        flag = event.get("flag")
        user_id = event.get("user_id")
        comment = event.get("comment") or ""

        if not flag:
            logger.warning(f"自动同意插件：好友请求缺少 flag，已跳过（{user_id}）。")
            return

        ok = await self._call_action(
            bot,
            "set_friend_add_request",
            flag=flag,
            approve=True,
        )
        if ok:
            logger.info(
                f"自动同意插件：已同意好友请求 {user_id}（验证信息：{comment}）。"
            )
        else:
            logger.warning(f"自动同意插件：同意好友请求失败（{user_id}）。")

    async def _approve_group_invite(self, bot: Any, event: Any) -> None:
        """同意他人拉机器人进群的邀请。"""
        flag = event.get("flag")
        group_id = event.get("group_id")
        inviter_id = event.get("user_id")

        if not flag:
            logger.warning(f"自动同意插件：群邀请缺少 flag，已跳过（群 {group_id}）。")
            return

        ok = await self._call_action(
            bot,
            "set_group_add_request",
            flag=flag,
            sub_type="invite",
            approve=True,
        )
        if ok:
            logger.info(
                f"自动同意插件：已同意 {inviter_id} 的邀请，加入群 {group_id}。"
            )
        else:
            logger.warning(f"自动同意插件：同意群邀请失败（群 {group_id}）。")

    async def _call_action(self, bot: Any, action: str, **params: Any) -> bool:
        """调用 OneBot API，失败时重试一次。"""
        for attempt in (1, 2):
            try:
                await bot.call_action(action, **params)
                return True
            except Exception as exc:  # noqa: BLE001 - OneBot API 错误类型不固定
                logger.error(
                    f"自动同意插件：调用 {action} 失败（第 {attempt} 次）：{exc}"
                )
                if attempt == 1:
                    await asyncio.sleep(1)
        return False

    async def terminate(self) -> None:
        """插件卸载时移除监听并停止巡检。"""
        if self._watch_task is not None:
            self._watch_task.cancel()
            with suppress(asyncio.CancelledError):
                await self._watch_task
            self._watch_task = None

        for bot, handler in self._hooked.values():
            with suppress(Exception):
                bot.unsubscribe("request", handler)
        if self._hooked:
            logger.info("自动同意插件：已移除 OneBot 请求事件监听。")
        self._hooked.clear()
