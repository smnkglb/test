from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

MONTHS_GENITIVE = (
    "января",
    "февраля",
    "марта",
    "апреля",
    "мая",
    "июня",
    "июля",
    "августа",
    "сентября",
    "октября",
    "ноября",
    "декабря",
)


def now_utc() -> datetime:
    """Текущее время UTC без микросекунд."""
    return datetime.now(UTC).replace(microsecond=0)


def to_utc(value: datetime) -> datetime:
    """Перевести aware-datetime в UTC без микросекунд."""
    if value.tzinfo is None:
        raise ValueError("Ожидается datetime с часовым поясом.")
    return value.astimezone(UTC).replace(microsecond=0)


def iso_utc(value: datetime) -> str:
    """Строка для хранения в SQLite. Формат всегда одинаковый и сравнивается лексикографически."""
    return to_utc(value).isoformat(timespec="seconds")


def from_iso(value: str) -> datetime:
    result = datetime.fromisoformat(value)
    if result.tzinfo is None:
        return result.replace(tzinfo=UTC)
    return result


def local_midnight(day: date, tz: ZoneInfo) -> datetime:
    return datetime.combine(day, time.min, tzinfo=tz)


def end_of_local_day(day: date, tz: ZoneInfo) -> datetime:
    return datetime.combine(day, time(23, 59, 59), tzinfo=tz)


def format_day(day: date, *, include_year: bool = True) -> str:
    month = MONTHS_GENITIVE[day.month - 1]
    if include_year:
        return f"{day.day} {month} {day.year}"
    return f"{day.day} {month}"


def format_period(start_local: datetime, end_exclusive_local: datetime) -> str:
    """Человеческий заголовок периода. Конец передаётся не включающим."""
    start = start_local.date()
    end = (end_exclusive_local - timedelta(days=1)).date()
    if start == end:
        return format_day(start)

    if start.year == end.year and start.month == end.month:
        return f"{start.day}–{end.day} {MONTHS_GENITIVE[start.month - 1]} {start.year}"

    if start.year == end.year:
        return (
            f"{start.day} {MONTHS_GENITIVE[start.month - 1]} – "
            f"{end.day} {MONTHS_GENITIVE[end.month - 1]} {start.year}"
        )

    return (
        f"{start.day} {MONTHS_GENITIVE[start.month - 1]} {start.year} – "
        f"{end.day} {MONTHS_GENITIVE[end.month - 1]} {end.year}"
    )


def format_datetime_local(value: datetime) -> str:
    """Для Excel и отладочных сообщений. Ожидает уже локальное время."""
    return value.strftime("%d.%m.%Y %H:%M")


def format_when(value_local: datetime, now_local: datetime) -> str:
    """Короткая подпись момента: «14:30», «завтра, 07:00», «24 декабря, 07:00»."""
    clock = value_local.strftime("%H:%M")
    if value_local.date() == now_local.date():
        return clock
    if value_local.date() == now_local.date() + timedelta(days=1):
        return f"завтра, {clock}"
    include_year = value_local.year != now_local.year
    return f"{format_day(value_local.date(), include_year=include_year)}, {clock}"


def current_monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


def previous_week_bounds(now_local: datetime) -> tuple[datetime, datetime]:
    """Прошлая календарная неделя: с понедельника 00:00 до понедельника 00:00."""
    tz = now_local.tzinfo
    if tz is None:
        raise ValueError("Ожидается aware-datetime.")
    monday = current_monday(now_local.date())
    start = monday - timedelta(days=7)
    return local_midnight(start, tz), local_midnight(monday, tz)  # type: ignore[arg-type]


def week_bounds_for_key(key: date, tz: ZoneInfo) -> tuple[datetime, datetime]:
    start = local_midnight(key, tz)
    end = local_midnight(key + timedelta(days=7), tz)
    return start, end


def weekly_due_key(now_local: datetime, report_time: time) -> date | None:
    """Ключ отчёта, который уже пора отправить.

    Отчёт уходит по понедельникам в report_time и содержит предыдущую
    календарную неделю. Ключ — понедельник отчётной недели.
    """
    tz = now_local.tzinfo
    if tz is None:
        raise ValueError("Ожидается aware-datetime.")
    monday = current_monday(now_local.date())
    scheduled = datetime.combine(monday, report_time, tzinfo=tz)  # type: ignore[arg-type]
    if now_local >= scheduled:
        return monday - timedelta(days=7)
    return None


def latest_due_week_key(now_local: datetime, report_time: time) -> date:
    """Ключ последнего отчёта, который должен был бы уйти к этому моменту.

    Нужен только для первичной настройки: не отправлять пользователю отчёт
    за неделю, которая была до знакомства с ботом.
    """
    tz = now_local.tzinfo
    if tz is None:
        raise ValueError("Ожидается aware-datetime.")
    monday = current_monday(now_local.date())
    scheduled = datetime.combine(monday, report_time, tzinfo=tz)  # type: ignore[arg-type]
    if now_local >= scheduled:
        return monday - timedelta(days=7)
    return monday - timedelta(days=14)
