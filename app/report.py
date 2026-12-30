from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from .db import Activity, Database, JournalEntry
from .journal import JOURNAL_LABELS
from .labels import KIND_ICONS, KIND_LABELS, STATUS_LABELS
from .presenters import esc, short
from .timeutil import format_datetime_local, format_period, to_utc

_MESSAGE_BUDGET = 3900
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")

_TITLE_FILL = PatternFill("solid", fgColor="1F4E78")
_HEADER_FILL = PatternFill("solid", fgColor="D9EAF7")
_TOTAL_FILL = PatternFill("solid", fgColor="F2F7FB")
_SECTION_FILL = PatternFill("solid", fgColor="EAF2F8")
_STATUS_FILLS = {
    "done": PatternFill("solid", fgColor="E2EFDA"),
    "partial": PatternFill("solid", fgColor="FFF2CC"),
    "failed": PatternFill("solid", fgColor="FCE4D6"),
}
_THIN = Side(style="thin", color="B7C9D6")
_BORDER = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)


@dataclass(slots=True)
class ReportData:
    title: str
    period_label: str
    start_local: datetime
    end_local: datetime
    message: str
    file_path: Path
    done: list[Activity]
    partial: list[Activity]
    failed: list[Activity]
    knowledge: list[JournalEntry]
    ability: list[JournalEntry]
    skill: list[JournalEntry]


def build_report(
    db: Database,
    *,
    start_local: datetime,
    end_exclusive_local: datetime,
    reports_dir: Path,
    title: str,
    tz: ZoneInfo,
    now: datetime | None = None,
) -> ReportData:
    """Собрать отчёт за [start_local, end_exclusive_local)."""
    if start_local.tzinfo is None or end_exclusive_local.tzinfo is None:
        raise ValueError("Ожидаются aware-datetime.")
    if end_exclusive_local <= start_local:
        raise ValueError("Конец периода должен быть позже начала.")

    start_utc = to_utc(start_local)
    end_utc = to_utc(end_exclusive_local)
    activities = db.closed_between(start_utc, end_utc)
    journal = db.journal_between(start_utc, end_utc)

    done = [item for item in activities if item.status == "done"]
    partial = [item for item in activities if item.status == "partial"]
    failed = [item for item in activities if item.status == "failed"]
    knowledge = [item for item in journal if item.kind == "knowledge"]
    ability = [item for item in journal if item.kind == "ability"]
    skill = [item for item in journal if item.kind == "skill"]

    period_label = format_period(start_local, end_exclusive_local)
    message = _render_message(
        title=title,
        period_label=period_label,
        done=done,
        partial=partial,
        failed=failed,
        knowledge=knowledge,
        ability=ability,
        skill=skill,
    )

    reports_dir.mkdir(parents=True, exist_ok=True)
    end_inclusive = (end_exclusive_local - timedelta(days=1)).date()
    file_name = (
        f"weekly_report_{start_local.date().isoformat()}_"
        f"{end_inclusive.isoformat()}.xlsx"
    )
    file_path = reports_dir / file_name
    _write_xlsx(
        file_path,
        title=title,
        period_label=period_label,
        tz=tz,
        done=done,
        partial=partial,
        failed=failed,
        knowledge=knowledge,
        ability=ability,
        skill=skill,
    )

    db.record_report(
        label=title,
        period_start=start_utc,
        period_end=end_utc,
        file_path=file_path,
        created_at=now,
    )

    return ReportData(
        title=title,
        period_label=period_label,
        start_local=start_local,
        end_local=end_exclusive_local,
        message=message,
        file_path=file_path,
        done=done,
        partial=partial,
        failed=failed,
        knowledge=knowledge,
        ability=ability,
        skill=skill,
    )


def _activity_inline(activity: Activity) -> str:
    prefix = "" if activity.kind == "work" else f"{KIND_ICONS.get(activity.kind, '')} "
    return esc(short(prefix + activity.title, 140))


def _section(
    title: str,
    items: list[str],
    *,
    budget: int,
    max_items: int,
    empty: str,
) -> str:
    lines = [title]
    if not items:
        lines.append(empty)
        return "\n".join(lines)

    used = len(title) + 1
    shown = 0
    for item in items:
        if shown >= max_items:
            break
        line = f"• {item}"
        reserve = 45  # место под строку «…и ещё N — смотри таблицу.»
        if shown > 0 and used + len(line) + 1 + reserve > budget:
            break
        lines.append(line)
        used += len(line) + 1
        shown += 1

    remaining = len(items) - shown
    if remaining:
        lines.append(f"…и ещё {remaining} — смотри таблицу.")
    return "\n".join(lines)


def _render_message(
    *,
    title: str,
    period_label: str,
    done: list[Activity],
    partial: list[Activity],
    failed: list[Activity],
    knowledge: list[JournalEntry],
    ability: list[JournalEntry],
    skill: list[JournalEntry],
) -> str:
    header = f"📊 <b>{esc(title)}</b>\n<i>{esc(period_label)}</i>"
    summary = (
        f"✅ Сделано: {len(done)} · 🟡 Частично: {len(partial)} · "
        f"❌ Не сделано: {len(failed)}\n"
        f"📚 Знания: {len(knowledge)} · 🛠 Умения: {len(ability)} · "
        f"🏆 Навыки: {len(skill)}"
    )

    blocks = [header, summary]
    blocks.append(
        _section(
            "✅ <b>Сделано</b>",
            [_activity_inline(item) for item in done],
            budget=900,
            max_items=12,
            empty="— за этот период ничего не закрыто.",
        )
    )
    if partial:
        blocks.append(
            _section(
                "🟡 <b>Частично</b>",
                [_activity_inline(item) for item in partial],
                budget=300,
                max_items=4,
                empty="",
            )
        )
    if failed:
        blocks.append(
            _section(
                "❌ <b>Не сделано</b>",
                [_activity_inline(item) for item in failed],
                budget=300,
                max_items=4,
                empty="",
            )
        )
    blocks.append(
        _section(
            "📚 <b>Знания</b>",
            [esc(short(item.text, 140)) for item in knowledge],
            budget=650,
            max_items=10,
            empty="— пока пусто.",
        )
    )
    blocks.append(
        _section(
            "🛠 <b>Умения</b>",
            [esc(short(item.text, 140)) for item in ability],
            budget=450,
            max_items=7,
            empty="— пока пусто.",
        )
    )
    blocks.append(
        _section(
            "🏆 <b>Навыки</b>",
            [esc(short(item.text, 140)) for item in skill],
            budget=450,
            max_items=7,
            empty="— пока пусто.",
        )
    )
    blocks.append("📎 <i>Полные списки — в Excel-таблице во вложении.</i>")
    message = "\n\n".join(blocks)
    if len(message) > _MESSAGE_BUDGET:
        # Практически недостижимо при текущих бюджетах, но лучше не отправить
        # сообщение, которое Telegram отклонит из-за длины.
        message = message[: _MESSAGE_BUDGET - 1].rstrip() + "…"
    return message


def _clean_text(value: str) -> str:
    cleaned = _CONTROL_CHARS_RE.sub("", value)
    return cleaned[:32767]


def _set_text(cell, value: str) -> None:
    """Записать строку строго как текст, не как формулу Excel."""
    cell.value = _clean_text(value)
    cell.data_type = "s"


def _style_header(ws: Worksheet, row: int, columns: int) -> None:
    for column in range(1, columns + 1):
        cell = ws.cell(row=row, column=column)
        cell.fill = _HEADER_FILL
        cell.font = Font(bold=True, color="1F4E78")
        cell.alignment = Alignment(vertical="center", wrap_text=True)
        cell.border = _BORDER


def _set_widths(ws: Worksheet, widths: dict[int, float]) -> None:
    for column, width in widths.items():
        ws.column_dimensions[get_column_letter(column)].width = width


def _write_activities_sheet(
    ws: Worksheet,
    activities: list[Activity],
    tz: ZoneInfo,
) -> None:
    ws.sheet_view.showGridLines = False
    headers = ["Дата закрытия", "Дедлайн", "Дело", "Тип", "Статус", "Комментарий"]
    for column, header in enumerate(headers, start=1):
        _set_text(ws.cell(row=1, column=column), header)
    _style_header(ws, 1, len(headers))

    for row_index, activity in enumerate(activities, start=2):
        completed = (
            activity.completed_at.astimezone(tz).replace(tzinfo=None)
            if activity.completed_at
            else None
        )
        deadline = activity.deadline_at.astimezone(tz).replace(tzinfo=None)
        ws.cell(
            row=row_index, column=1, value=completed
        ).number_format = "dd.mm.yyyy hh:mm"
        ws.cell(
            row=row_index, column=2, value=deadline
        ).number_format = "dd.mm.yyyy hh:mm"
        _set_text(ws.cell(row=row_index, column=3), activity.title)
        _set_text(
            ws.cell(row=row_index, column=4),
            KIND_LABELS.get(activity.kind, activity.kind),
        )
        status_cell = ws.cell(row=row_index, column=5)
        _set_text(status_cell, STATUS_LABELS.get(activity.status, activity.status))
        status_cell.fill = _STATUS_FILLS.get(activity.status, PatternFill())
        _set_text(ws.cell(row=row_index, column=6), activity.result_note or "")

        for column in range(1, len(headers) + 1):
            cell = ws.cell(row=row_index, column=column)
            cell.border = _BORDER
            cell.alignment = Alignment(
                vertical="top",
                wrap_text=column in (3, 6),
                horizontal="left",
            )

    ws.freeze_panes = "A2"
    ws.auto_filter.ref = (
        f"A1:{get_column_letter(len(headers))}{max(1, len(activities) + 1)}"
    )
    _set_widths(ws, {1: 19, 2: 19, 3: 46, 4: 14, 5: 16, 6: 46})


def _write_journal_sheet(
    ws: Worksheet,
    entries: list[JournalEntry],
    tz: ZoneInfo,
) -> None:
    ws.sheet_view.showGridLines = False
    headers = ["Дата", "Тип", "Запись", "Связано с делом"]
    for column, header in enumerate(headers, start=1):
        _set_text(ws.cell(row=1, column=column), header)
    _style_header(ws, 1, len(headers))

    for row_index, entry in enumerate(entries, start=2):
        local_date = entry.created_at.astimezone(tz).replace(tzinfo=None)
        date_cell = ws.cell(row=row_index, column=1, value=local_date)
        date_cell.number_format = "dd.mm.yyyy hh:mm"
        _set_text(
            ws.cell(row=row_index, column=2), JOURNAL_LABELS.get(entry.kind, entry.kind)
        )
        _set_text(ws.cell(row=row_index, column=3), entry.text)
        _set_text(ws.cell(row=row_index, column=4), entry.activity_title or "")

        for column in range(1, len(headers) + 1):
            cell = ws.cell(row=row_index, column=column)
            cell.border = _BORDER
            cell.alignment = Alignment(vertical="top", wrap_text=column in (3, 4))

    ws.freeze_panes = "A2"
    ws.auto_filter.ref = (
        f"A1:{get_column_letter(len(headers))}{max(1, len(entries) + 1)}"
    )
    _set_widths(ws, {1: 19, 2: 14, 3: 70, 4: 44})


def _write_summary_sheet(
    ws: Worksheet,
    *,
    title: str,
    period_label: str,
    done: list[Activity],
    partial: list[Activity],
    failed: list[Activity],
    knowledge: list[JournalEntry],
    ability: list[JournalEntry],
    skill: list[JournalEntry],
    tz: ZoneInfo,
) -> None:
    ws.sheet_view.showGridLines = False
    ws.merge_cells("A1:C1")
    title_cell = ws["A1"]
    _set_text(title_cell, title)
    title_cell.fill = _TITLE_FILL
    title_cell.font = Font(bold=True, color="FFFFFF", size=16)
    title_cell.alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[1].height = 28

    _set_text(ws["A2"], "Период")
    ws["A2"].font = Font(bold=True)
    ws.merge_cells("B2:C2")
    _set_text(ws["B2"], period_label)
    ws["B2"].alignment = Alignment(horizontal="left")
    ws["B2"].fill = _SECTION_FILL

    _set_text(ws["A4"], "Показатель")
    _set_text(ws["B4"], "Количество")
    _style_header(ws, 4, 2)

    rows = [
        ("Сделано дел", len(done)),
        ("Частично", len(partial)),
        ("Не сделано", len(failed)),
        ("Знания", len(knowledge)),
        ("Умения", len(ability)),
        ("Навыки", len(skill)),
    ]
    for index, (label, value) in enumerate(rows, start=5):
        label_cell = ws.cell(row=index, column=1)
        _set_text(label_cell, label)
        label_cell.border = _BORDER
        value_cell = ws.cell(row=index, column=2, value=value)
        value_cell.border = _BORDER
        value_cell.alignment = Alignment(horizontal="center")
        if index in (5, 6, 7):
            label_cell.fill = _TITLE_FILL
            label_cell.font = Font(color="FFFFFF")
        else:
            label_cell.fill = _TOTAL_FILL

    _set_text(ws["A12"], "Подробности:")
    ws["A12"].font = Font(bold=True, color="1F4E78")
    _set_text(ws["A13"], "Лист «Дела» — все закрытые за период дела.")
    _set_text(ws["A14"], "Лист «Дневник» — знания, умения и навыки.")
    _set_text(
        ws["A16"],
        "Сформировано: " + format_datetime_local(datetime.now(tz)),
    )

    _set_widths(ws, {1: 30, 2: 20, 3: 34})


def _write_xlsx(
    file_path: Path,
    *,
    title: str,
    period_label: str,
    tz: ZoneInfo,
    done: list[Activity],
    partial: list[Activity],
    failed: list[Activity],
    knowledge: list[JournalEntry],
    ability: list[JournalEntry],
    skill: list[JournalEntry],
) -> None:
    workbook = Workbook()
    summary_sheet = workbook.active
    summary_sheet.title = "Итоги"
    activities_sheet = workbook.create_sheet("Дела")
    journal_sheet = workbook.create_sheet("Дневник")

    _write_summary_sheet(
        summary_sheet,
        title=title,
        period_label=period_label,
        done=done,
        partial=partial,
        failed=failed,
        knowledge=knowledge,
        ability=ability,
        skill=skill,
        tz=tz,
    )
    closed = sorted(
        done + partial + failed,
        key=lambda item: item.completed_at or item.created_at,
    )
    _write_activities_sheet(activities_sheet, closed, tz)
    all_journal = sorted(
        knowledge + ability + skill,
        key=lambda item: item.created_at,
    )
    _write_journal_sheet(journal_sheet, all_journal, tz)

    workbook.properties.creator = "Work Diary Bot"
    workbook.properties.title = title
    workbook.active = 0
    file_path.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(file_path)
