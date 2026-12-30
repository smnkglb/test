from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import time
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent


class ConfigError(RuntimeError):
    """Понятная ошибка конфигурации, которую можно показать пользователю."""


def _env(name: str, default: str | None = None) -> str:
    value = os.getenv(name)
    if value is None:
        if default is None:
            raise ConfigError(f"Не задана переменная {name}. Проверь файл .env.")
        return default
    return value.strip()


def _parse_time(value: str, name: str) -> time:
    parts = value.split(":")
    if len(parts) != 2:
        raise ConfigError(f"{name} должна быть в формате HH:MM, например 07:00.")
    try:
        hour, minute = (int(part) for part in parts)
        return time(hour=hour, minute=minute)
    except ValueError as exc:
        raise ConfigError(
            f"{name} должна быть в формате HH:MM, например 07:00."
        ) from exc


def _parse_path(value: str, name: str) -> Path:
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = BASE_DIR / path
    return path


@dataclass(frozen=True, slots=True)
class Config:
    bot_token: str
    owner_id: int
    timezone: ZoneInfo
    timezone_name: str
    morning_time: time
    weekly_report_time: time
    checkin_grace_minutes: int
    database_path: Path
    reports_dir: Path


def load_config() -> Config:
    env_file = BASE_DIR / ".env"
    load_dotenv(env_file)

    token = _env("BOT_TOKEN")
    if not token or ":" not in token:
        raise ConfigError(
            "BOT_TOKEN не задан или имеет неверный формат. "
            "Возьми токен у @BotFather и впиши его в .env."
        )

    raw_owner_id = _env("OWNER_ID")
    try:
        owner_id = int(raw_owner_id)
    except ValueError as exc:
        raise ConfigError(
            "OWNER_ID должен быть числом — твой Telegram user id."
        ) from exc
    if owner_id <= 0:
        raise ConfigError("OWNER_ID должен быть положительным числом.")

    timezone_name = _env("TIMEZONE", "Europe/Moscow")
    try:
        timezone = ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError as exc:
        raise ConfigError(
            f"Неизвестный часовой пояс TIMEZONE={timezone_name!r}."
        ) from exc

    morning_time = _parse_time(_env("MORNING_TIME", "07:00"), "MORNING_TIME")
    weekly_report_time = _parse_time(
        _env("WEEKLY_REPORT_TIME", "09:00"), "WEEKLY_REPORT_TIME"
    )

    raw_grace = _env("CHECKIN_GRACE_MINUTES", "180")
    try:
        grace = int(raw_grace)
    except ValueError as exc:
        raise ConfigError(
            "CHECKIN_GRACE_MINUTES должен быть целым числом минут."
        ) from exc
    if not 1 <= grace <= 1440:
        raise ConfigError("CHECKIN_GRACE_MINUTES должен быть от 1 до 1440 минут.")

    database_path = _parse_path(
        _env("DATABASE_PATH", "data/diary.sqlite3"), "DATABASE_PATH"
    )
    reports_dir = _parse_path(_env("REPORTS_DIR", "reports"), "REPORTS_DIR")

    return Config(
        bot_token=token,
        owner_id=owner_id,
        timezone=timezone,
        timezone_name=timezone_name,
        morning_time=morning_time,
        weekly_report_time=weekly_report_time,
        checkin_grace_minutes=grace,
        database_path=database_path,
        reports_dir=reports_dir,
    )
