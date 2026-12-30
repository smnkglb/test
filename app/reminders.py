from __future__ import annotations

from datetime import datetime, timedelta

from aiogram import Bot

from .config import Config
from .db import Database
from .keyboards import morning_keyboard
from .keys import LAST_MORNING_DATE
from .presenters import morning_text
from .timeutil import end_of_local_day


def morning_due(db: Database, now_local: datetime, config: Config) -> bool:
    """Пора ли задавать утренний вопрос о планах."""
    if now_local.time() < config.morning_time:
        return False
    last_morning = db.get_setting(LAST_MORNING_DATE)
    return not last_morning or last_morning < now_local.date().isoformat()


async def send_morning_prompt(
    bot: Bot,
    db: Database,
    config: Config,
    now_local: datetime,
) -> None:
    today = now_local.date()
    auto_failed = db.count_auto_failed_on(today - timedelta(days=1))
    db.set_pending_input(
        config.owner_id,
        "plan",
        {},
        expires_at=end_of_local_day(today, config.timezone),
    )
    await bot.send_message(
        chat_id=config.owner_id,
        text=morning_text(config, auto_failed_yesterday=auto_failed),
        reply_markup=morning_keyboard(),
    )
    db.set_setting(LAST_MORNING_DATE, today.isoformat())
