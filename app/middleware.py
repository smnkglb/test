from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any

from aiogram.dispatcher.middlewares.base import BaseMiddleware
from aiogram.exceptions import TelegramAPIError
from aiogram.types import CallbackQuery, Message

logger = logging.getLogger(__name__)


class OwnerOnlyMiddleware(BaseMiddleware):
    """Пускать в бот только владельца и только в личном чате."""

    def __init__(self, owner_id: int) -> None:
        self.owner_id = owner_id

    async def __call__(
        self,
        handler: Callable[[Any, dict[str, Any]], Awaitable[Any]],
        event: Any,
        data: dict[str, Any],
    ) -> Any:
        user = getattr(event, "from_user", None)
        if user is None:
            return None

        if user.id != self.owner_id:
            if isinstance(event, Message):
                if event.chat.type == "private":
                    await event.answer(
                        "Это личный бот. Если ты его владелец, впиши свой Telegram ID "
                        f"в OWNER_ID в .env: <code>{user.id}</code>."
                    )
            elif isinstance(event, CallbackQuery):
                try:
                    await event.answer("Это личный бот.", show_alert=True)
                except TelegramAPIError:
                    logger.debug("Не удалось ответить на callback", exc_info=True)
            return None

        chat = None
        if isinstance(event, Message):
            chat = event.chat
        elif isinstance(event, CallbackQuery) and event.message is not None:
            chat = event.message.chat

        if chat is not None and chat.type != "private":
            if isinstance(event, Message):
                await event.answer("Я работаю только в личном чате.")
            elif isinstance(event, CallbackQuery):
                try:
                    await event.answer("Только в личном чате.", show_alert=True)
                except TelegramAPIError:
                    logger.debug("Не удалось ответить на callback", exc_info=True)
            return None

        return await handler(event, data)
