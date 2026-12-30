from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta

MAX_PLAN_ITEMS = 20
MAX_TITLE_LENGTH = 160
START_REMINDER_MINUTES = 15

_BULLET_RE = re.compile(r"^\s*(?:[-*•·]\s+|\d+[.)]\s+)")
_TIME_TOKEN = r"\d{1,2}[:.]\d{2}"
_TIME_RE = rf"(?P<time>{_TIME_TOKEN})"
_RANGE_SEP = r"[-–—]"

# «Дело — 14:30», «Дело | 14:30», «Дело: 14:30»
_TRAILING_SEPARATOR_RE = re.compile(
    rf"^(?P<title>.+?)\s*(?:—|–|\||@|-|:)\s*{_TIME_RE}\s*$"
)
# «Дело — 14:00–15:00», «Дело 14:00-15:00»
_INTERVAL_TRAILING_RE = re.compile(
    rf"^(?P<title>.+?)\s*(?:—|–|\||@|:|-)?\s*"
    rf"(?P<start>{_TIME_TOKEN})\s*{_RANGE_SEP}\s*"
    rf"(?P<end>{_TIME_TOKEN})\s*$"
)
# «Дело с 14:00 до 15:00», «Дело от 14:00 по 15:00»
_INTERVAL_PHRASE_RE = re.compile(
    rf"^(?P<title>.+?)\s+(?:с|от)\s+(?P<start>{_TIME_TOKEN})\s+"
    rf"(?:до|по)\s+(?P<end>{_TIME_TOKEN})\s*$",
    re.IGNORECASE,
)
# «14:00–15:00 — Дело», «14:00-15:00 Дело»
_INTERVAL_TIME_FIRST_RE = re.compile(
    rf"^(?P<start>{_TIME_TOKEN})\s*{_RANGE_SEP}\s*"
    rf"(?P<end>{_TIME_TOKEN})\s*(?:—|–|-|\||:)?\s*"
    rf"(?P<title>.+)$"
)
# «Позвонить в 14:30», «Сделать до 14:30», «Сделать к 14:30»
_TRAILING_PREPOSITION_RE = re.compile(
    rf"^(?P<title>.+?)\s+(?:в|к|до)\s+{_TIME_RE}\s*$",
    re.IGNORECASE,
)
# «14:30 — Дело», «14:30 Дело», «14.30 Дело»
_TIME_FIRST_RE = re.compile(rf"^{_TIME_RE}\s*(?:—|–|\||-|:)?\s*(?P<title>.+)$")
# «Сделать отчёт 14:30»
_TRAILING_BARE_TIME_RE = re.compile(rf"^(?P<title>.+?)\s+{_TIME_RE}\s*$")
_ONLY_TIME_RE = re.compile(rf"^{_TIME_RE}$")
_ONLY_INTERVAL_RE = re.compile(rf"^{_TIME_TOKEN}\s*{_RANGE_SEP}\s*{_TIME_TOKEN}$")
_ONLY_INTERVAL_PHRASE_RE = re.compile(
    rf"^(?:с|от)\s+{_TIME_TOKEN}\s+(?:до|по)\s+{_TIME_TOKEN}$",
    re.IGNORECASE,
)

_NO_PLAN_PHRASES = {
    "нет",
    "ничего",
    "нечего",
    "планов нет",
    "нет планов",
    "без планов",
    "ничего не планирую",
    "ничего не буду",
    "-",
    "—",
}


@dataclass(slots=True)
class PlanItem:
    title: str
    deadline: datetime
    start: datetime | None = None


@dataclass(slots=True)
class PlanParseError:
    line_no: int
    line: str
    reason: str


@dataclass(slots=True)
class PlanParseResult:
    items: list[PlanItem] = field(default_factory=list)
    errors: list[PlanParseError] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


@dataclass(slots=True)
class _RawEntry:
    title: str
    clock: time
    start_clock: time | None = None


def is_no_plans_text(text: str) -> bool:
    normalized = " ".join(text.strip().lower().split())
    normalized = normalized.rstrip(".!")
    return normalized in _NO_PLAN_PHRASES


def _clean_line(line: str) -> str:
    return " ".join(line.strip().split())


def _strip_bullet(line: str) -> str:
    return _BULLET_RE.sub("", line, count=1)


def _parse_clock(raw: str) -> time | None:
    normalized = raw.replace(".", ":")
    try:
        hour_text, minute_text = normalized.split(":")
        hour, minute = int(hour_text), int(minute_text)
    except (ValueError, TypeError):
        return None
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    return time(hour=hour, minute=minute)


def _extract_entry(line: str) -> tuple[_RawEntry | None, str | None]:
    """Вернуть (запись, причина_ошибки)."""
    if (
        _ONLY_TIME_RE.match(line)
        or _ONLY_INTERVAL_RE.match(line)
        or _ONLY_INTERVAL_PHRASE_RE.match(line)
    ):
        return None, "не указано название дела."

    match = None
    is_interval = False
    for pattern, interval in (
        (_INTERVAL_PHRASE_RE, True),
        (_INTERVAL_TIME_FIRST_RE, True),
        (_INTERVAL_TRAILING_RE, True),
        (_TRAILING_SEPARATOR_RE, False),
        (_TRAILING_PREPOSITION_RE, False),
        (_TIME_FIRST_RE, False),
        (_TRAILING_BARE_TIME_RE, False),
    ):
        match = pattern.match(line)
        if match:
            is_interval = interval
            break

    if match is None:
        return None, "не указан дедлайн (нужно, например: «Дело — 14:30»)."

    title = _clean_line(match.group("title"))
    title = title.strip(" \t—–-|:")
    if not title:
        return None, "не указано название дела."
    if len(title) > MAX_TITLE_LENGTH:
        return None, f"название слишком длинное (максимум {MAX_TITLE_LENGTH} символов)."

    if is_interval:
        raw_start = match.group("start")
        raw_end = match.group("end")
        start_clock = _parse_clock(raw_start)
        if start_clock is None:
            return None, f"некорректное время начала «{raw_start}»."
        end_clock = _parse_clock(raw_end)
        if end_clock is None:
            return None, f"некорректное время окончания «{raw_end}»."
        if start_clock >= end_clock:
            return None, "конец интервала должен быть позже начала."
        return _RawEntry(
            title=title,
            clock=end_clock,
            start_clock=start_clock,
        ), None

    raw_time = match.group("time")
    clock = _parse_clock(raw_time)
    if clock is None:
        return None, f"некорректное время «{raw_time}»."
    return _RawEntry(title=title, clock=clock), None


def parse_plan_text(text: str, now_local: datetime) -> PlanParseResult:
    """Разобрать список дел. Дедлайны считаются на сегодняшнюю локальную дату."""
    if now_local.tzinfo is None:
        raise ValueError("Ожидается aware-datetime.")

    result = PlanParseResult()
    raw_lines = text.splitlines()
    non_empty = [
        (number, line) for number, line in enumerate(raw_lines, start=1) if line.strip()
    ]

    if not non_empty:
        result.errors.append(PlanParseError(0, "", "пустой список дел."))
        return result

    if len(non_empty) > MAX_PLAN_ITEMS:
        result.errors.append(
            PlanParseError(
                0,
                "",
                f"слишком много дел за один раз (максимум {MAX_PLAN_ITEMS}).",
            )
        )
        return result

    for number, raw_line in non_empty:
        line = _strip_bullet(_clean_line(raw_line))
        if not line:
            continue
        entry, error = _extract_entry(line)
        if entry is None:
            result.errors.append(
                PlanParseError(
                    number, raw_line.strip(), error or "не удалось разобрать строку."
                )
            )
            continue

        deadline = datetime.combine(
            now_local.date(),
            entry.clock,
            tzinfo=now_local.tzinfo,
        )
        if entry.start_clock is not None:
            start = datetime.combine(
                now_local.date(),
                entry.start_clock,
                tzinfo=now_local.tzinfo,
            )
            if deadline <= now_local:
                result.errors.append(
                    PlanParseError(
                        number,
                        raw_line.strip(),
                        f"интервал {start.strftime('%H:%M')}–{deadline.strftime('%H:%M')} "
                        "уже прошёл.",
                    )
                )
                continue
            result.items.append(
                PlanItem(
                    title=entry.title,
                    deadline=deadline,
                    start=start,
                )
            )
            continue

        if deadline <= now_local:
            result.errors.append(
                PlanParseError(
                    number,
                    raw_line.strip(),
                    f"время {entry.clock.strftime('%H:%M')} уже прошло.",
                )
            )
            continue
        result.items.append(PlanItem(title=entry.title, deadline=deadline))

    return result


def parse_deadline_input(
    text: str, now_local: datetime
) -> tuple[datetime | None, str | None]:
    """Разобрать новый дедлайн: «HH:MM», «в HH:MM», «+30», «через 30 минут»."""
    if now_local.tzinfo is None:
        raise ValueError("Ожидается aware-datetime.")

    normalized = " ".join(text.strip().lower().replace("ё", "е").split())
    if not normalized:
        return None, "пустой ответ."

    plus_minutes = re.fullmatch(r"\+\s*(\d{1,4})\s*(?:м|мин|минут[ы]?)?", normalized)
    through_minutes = re.fullmatch(r"через\s+(\d{1,3})\s+минут[ы]?", normalized)
    minutes_only = re.fullmatch(r"(\d{1,3})\s*мин(?:ут[ы]?)?", normalized)

    if plus_minutes or through_minutes or minutes_only:
        match = plus_minutes or through_minutes or minutes_only
        minutes = int(match.group(1))  # type: ignore[union-attr]
        if minutes <= 0:
            return None, "интервал должен быть больше нуля."
        new_at = (now_local + timedelta(minutes=minutes)).replace(
            second=0, microsecond=0
        )
        return new_at, None

    time_match = re.fullmatch(r"(?:в|к|до|на)?\s*(\d{1,2}[:.]\d{2})", normalized)
    if time_match:
        clock = _parse_clock(time_match.group(1))
        if clock is None:
            return None, "некорректное время."
        new_at = datetime.combine(now_local.date(), clock, tzinfo=now_local.tzinfo)
        if new_at <= now_local:
            return None, f"время {clock.strftime('%H:%M')} уже прошло."
        return new_at, None

    return None, "не понял время. Напиши, например, «16:30» или «+30»."
