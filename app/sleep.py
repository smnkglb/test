from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from aiogram import Bot

from .config import Config
from .db import Activity, Database
from .keyboards import more_keyboard
from .keys import SLEEP_STARTED_AT, SLEEP_UNTIL
from .presenters import wake_active_text, wake_more_text
from .reminders import morning_due, send_morning_prompt
from .timeutil import from_iso, iso_utc

logger = logging.getLogger(__name__)

_CLOCK_RE = re.compile(r"^(?:до|в|к|на)?\s*(\d{1,2})[:.](\d{2})$")
_MINUTES_RE = re.compile(r"^(\d{1,4})$")
_MINUTES_UNIT_RE = re.compile(r"^(\d{1,4})\s*(?:м|мин|минут[ауы]?)$")
_HOURS_RE = re.compile(
    r"^(\d{1,2})\s*(?:ч|час(?:а|ов)?)"
    r"(?:\s*(\d{1,3})\s*(?:м|мин|минут[ауы]?)?)?$"
)


@dataclass(slots=True)
class WakeOutcome:
    duration: timedelta
    shifted_count: int
    active_tasks: list[Activity]


def parse_sleep_input(
    text: str,
    now_local: datetime,
    morning_time: time,
) -> tuple[datetime | None, str | None]:
    """Разобрать «поспать 30 минут» или «до 16:30».

    Время без даты трактуется как ближайшее будущее: если сегодня оно уже
    прошло, сон закончится завтра.
    """
    if now_local.tzinfo is None:
        raise ValueError("Ожидается aware-datetime.")

    normalized = " ".join(text.strip().lower().replace("ё", "е").split())
    if not normalized:
        return None, "пустой ответ."
    for prefix in ("буду спать ", "поспать ", "посплю ", "спать "):
        if normalized.startswith(prefix):
            normalized = normalized[len(prefix) :].strip()
            break
    if not normalized:
        return None, "пустой ответ."

    if normalized in {"утро", "до утра", "утром"}:
        wake_at = datetime.combine(
            now_local.date(), morning_time, tzinfo=now_local.tzinfo
        )
        if wake_at <= now_local:
            wake_at += timedelta(days=1)
        return wake_at, None

    clock_match = _CLOCK_RE.match(normalized)
    if clock_match:
        hour, minute = int(clock_match.group(1)), int(clock_match.group(2))
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            return None, "некорректное время."
        wake_at = datetime.combine(
            now_local.date(),
            time(hour=hour, minute=minute),
            tzinfo=now_local.tzinfo,
        )
        if wake_at <= now_local:
            wake_at += timedelta(days=1)
        return wake_at, None

    duration_text = normalized
    if duration_text.startswith("через "):
        duration_text = duration_text[len("через ") :].strip()
    if duration_text.startswith("+"):
        duration_text = duration_text[1:].strip()
    if duration_text.startswith("на "):
        duration_text = duration_text[len("на ") :].strip()

    if duration_text in {"час", "полчаса", "пол часа"}:
        total_minutes = 30 if "пол" in duration_text else 60
    else:
        total_minutes = 0
        match = _MINUTES_RE.match(duration_text)
        if match:
            total_minutes = int(match.group(1))
        else:
            match = _MINUTES_UNIT_RE.match(duration_text)
            if match:
                total_minutes = int(match.group(1))
            else:
                match = _HOURS_RE.match(duration_text)
                if match:
                    minutes = int(match.group(2) or 0)
                    total_minutes = int(match.group(1)) * 60 + minutes

    if total_minutes <= 0:
        return None, (
            "не понял время. Напиши, например: «30», «+45», «1 час», "
            "«16:30» или «07:00»."
        )
    if total_minutes > 24 * 60:
        return None, "слишком долго. Максимум — 24 часа."
    return now_local + timedelta(minutes=total_minutes), None


def _get_datetime_setting(db: Database, key: str) -> datetime | None:
    raw = db.get_setting(key)
    if not raw:
        return None
    try:
        return from_iso(raw)
    except ValueError:
        logger.warning("Повреждённое значение настройки %s=%r", key, raw)
        return None


def sleep_until(db: Database) -> datetime | None:
    return _get_datetime_setting(db, SLEEP_UNTIL)


def sleep_started_at(db: Database) -> datetime | None:
    return _get_datetime_setting(db, SLEEP_STARTED_AT)


def start_sleep(db: Database, now: datetime, wake_at: datetime) -> None:
    db.set_setting(SLEEP_STARTED_AT, iso_utc(now))
    db.set_setting(SLEEP_UNTIL, iso_utc(wake_at))


def finish_sleep(db: Database, tz: ZoneInfo, now: datetime) -> WakeOutcome | None:
    """Завершить сон и сдвинуть активные дела на фактическое время сна."""
    until = sleep_until(db)
    if until is None:
        return None

    started = sleep_started_at(db) or now
    duration = now - started
    if duration.total_seconds() < 0:
        duration = timedelta(0)

    shifted_count = db.shift_pending_activities(duration, tz, now)
    db.delete_setting(SLEEP_STARTED_AT)
    db.delete_setting(SLEEP_UNTIL)
    return WakeOutcome(
        duration=duration,
        shifted_count=shifted_count,
        active_tasks=db.list_active_tasks(),
    )


async def announce_wake(
    bot: Bot,
    db: Database,
    config: Config,
    now_local: datetime,
    outcome: WakeOutcome,
) -> None:
    """Сообщить о пробуждении и вернуть пользователя к делам.

    Если сон закончился уже после утреннего времени, вместо отдельного
    «проснулся» отправляем утренний вопрос о планах — это и есть возврат в цикл.
    """
    if morning_due(db, now_local, config):
        await send_morning_prompt(bot, db, config, now_local)
        return

    if outcome.active_tasks:
        await bot.send_message(
            chat_id=config.owner_id,
            text=wake_active_text(outcome.active_tasks, config.timezone),
        )
        return

    await bot.send_message(
        chat_id=config.owner_id,
        text=wake_more_text(),
        reply_markup=more_keyboard(0, retry=False),
    )
