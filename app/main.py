from __future__ import annotations

import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import (
    TelegramAPIError,
    TelegramNetworkError,
    TelegramUnauthorizedError,
)
from aiogram.types import BotCommand, ErrorEvent

from .config import load_config
from .db import Database
from .handlers import Handlers
from .middleware import OwnerOnlyMiddleware
from .scheduler import Scheduler

logger = logging.getLogger(__name__)

COMMANDS = [
    BotCommand(command="start", description="Запустить бота"),
    BotCommand(command="plan", description="Составить или дополнить план на сегодня"),
    BotCommand(command="today", description="Дела на сегодня"),
    BotCommand(command="journal", description="Записать знание, умение или навык"),
    BotCommand(command="sleep", description="Уйти в сон по таймеру"),
    BotCommand(command="wake", description="Проснуться раньше времени"),
    BotCommand(command="knowledge", description="Быстро записать знание"),
    BotCommand(command="ability", description="Быстро записать умение"),
    BotCommand(command="skill", description="Быстро записать навык"),
    BotCommand(command="report", description="Недельный отчёт"),
    BotCommand(command="help", description="Как устроен бот"),
]


def setup_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    logging.getLogger("aiogram.event").setLevel(logging.WARNING)


async def main() -> None:
    setup_logging()
    config = load_config()
    config.database_path.parent.mkdir(parents=True, exist_ok=True)
    config.reports_dir.mkdir(parents=True, exist_ok=True)

    db = Database(config.database_path)
    bot = Bot(
        token=config.bot_token,
        default=DefaultBotProperties(
            parse_mode=ParseMode.HTML,
            link_preview_is_disabled=True,
        ),
    )
    dispatcher = Dispatcher()
    dispatcher.message.outer_middleware(OwnerOnlyMiddleware(config.owner_id))
    dispatcher.callback_query.outer_middleware(OwnerOnlyMiddleware(config.owner_id))
    handlers = Handlers(bot, db, config)
    dispatcher.include_router(handlers.router)

    scheduler = Scheduler(bot, db, config)

    @dispatcher.errors()
    async def on_error(event: ErrorEvent) -> bool:
        logger.error("Ошибка при обработке update", exc_info=event.exception)
        try:
            await bot.send_message(
                config.owner_id,
                "⚠️ Внутренняя ошибка. Записал её в лог, попробуй действие ещё раз.",
            )
        except TelegramAPIError:
            logger.debug("Не удалось сообщить пользователю об ошибке", exc_info=True)
        return True

    try:
        me = await bot.get_me()
    except TelegramUnauthorizedError:
        logger.error("Telegram отклонил BOT_TOKEN. Проверь токен в .env.")
        await bot.session.close()
        db.close()
        raise SystemExit(1)
    except TelegramNetworkError:
        logger.warning("Telegram пока недоступен; продолжаю запуск.")
        me = None
    except TelegramAPIError:
        logger.warning("Не удалось получить данные бота при запуске", exc_info=True)
        me = None

    try:
        await bot.set_my_commands(COMMANDS)
    except TelegramAPIError:
        logger.warning("Не удалось обновить меню команд", exc_info=True)

    if me is not None:
        logger.info(
            "Бот @%s запущен. Владелец: %s. Часовой пояс: %s.",
            me.username,
            config.owner_id,
            config.timezone_name,
        )
    else:
        logger.info(
            "Бот запущен. Владелец: %s. Часовой пояс: %s.",
            config.owner_id,
            config.timezone_name,
        )

    scheduler.start()
    try:
        await dispatcher.start_polling(
            bot,
            allowed_updates=dispatcher.resolve_used_update_types(),
        )
    finally:
        await scheduler.stop()
        await bot.session.close()
        db.close()


def _run() -> None:
    asyncio.run(main())


if __name__ == "__main__":
    _run()
