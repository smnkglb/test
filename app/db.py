from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from .journal import MAX_JOURNAL_ENTRY_LENGTH
from .timeutil import (
    end_of_local_day,
    from_iso,
    iso_utc,
    now_utc,
    to_utc,
)

AUTO_FAIL_NOTE = "День закончился — отчёт не получен."
ACTIVITY_KINDS = ("work", "learning", "sport")
CLOSED_STATUSES = ("done", "partial", "failed")


@dataclass(slots=True)
class Activity:
    id: int
    kind: str
    title: str
    day: date
    deadline_at: datetime
    status: str
    checkin_sent: bool
    checkin_at: datetime
    result_note: str | None
    created_at: datetime
    completed_at: datetime | None
    start_at: datetime | None = None
    remind_at: datetime | None = None
    remind_sent: bool = False


@dataclass(slots=True)
class JournalEntry:
    id: int
    kind: str
    text: str
    activity_id: int | None
    created_at: datetime
    activity_title: str | None = None


@dataclass(slots=True)
class PendingInput:
    kind: str
    payload: dict[str, Any]
    expires_at: datetime | None
    created_at: datetime


@dataclass(slots=True)
class ReportRecord:
    id: int
    label: str
    period_start: datetime
    period_end: datetime
    file_path: str
    created_at: datetime


class Database:
    def __init__(self, path: str | Path) -> None:
        self.path = str(path)
        self.conn = sqlite3.connect(self.path)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.execute("PRAGMA busy_timeout = 5000")
        if self.path != ":memory:":
            self.conn.execute("PRAGMA journal_mode = WAL")
            self.conn.execute("PRAGMA synchronous = NORMAL")
        self._init_schema()

    def _init_schema(self) -> None:
        self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS activities (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                kind TEXT NOT NULL CHECK (kind IN ('work', 'learning', 'sport')),
                title TEXT NOT NULL,
                day TEXT NOT NULL,
                start_at TEXT,
                deadline_at TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending', 'done', 'partial', 'failed')),
                checkin_sent INTEGER NOT NULL DEFAULT 0,
                checkin_at TEXT NOT NULL,
                remind_at TEXT,
                remind_sent INTEGER NOT NULL DEFAULT 0,
                result_note TEXT,
                created_at TEXT NOT NULL,
                completed_at TEXT
            );

            CREATE INDEX IF NOT EXISTS idx_activities_due
                ON activities (status, checkin_sent, checkin_at);
            CREATE INDEX IF NOT EXISTS idx_activities_day
                ON activities (day);
            CREATE INDEX IF NOT EXISTS idx_activities_completed
                ON activities (completed_at);

            CREATE TABLE IF NOT EXISTS journal (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                kind TEXT NOT NULL CHECK (kind IN ('knowledge', 'ability', 'skill')),
                text TEXT NOT NULL,
                activity_id INTEGER REFERENCES activities(id) ON DELETE SET NULL,
                created_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_journal_created
                ON journal (created_at);

            CREATE TABLE IF NOT EXISTS pending_inputs (
                user_id INTEGER PRIMARY KEY,
                kind TEXT NOT NULL,
                payload TEXT NOT NULL DEFAULT '{}',
                expires_at TEXT,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS reports (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                label TEXT NOT NULL,
                period_start TEXT NOT NULL,
                period_end TEXT NOT NULL,
                file_path TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            """
        )
        self._migrate_schema()
        self.conn.commit()

    def _migrate_schema(self) -> None:
        """Добавить новые колонки в базу, созданную предыдущей версией бота."""
        columns = {
            row["name"] for row in self.conn.execute("PRAGMA table_info(activities)")
        }
        if "start_at" not in columns:
            self.conn.execute("ALTER TABLE activities ADD COLUMN start_at TEXT")
        if "remind_at" not in columns:
            self.conn.execute("ALTER TABLE activities ADD COLUMN remind_at TEXT")
        if "remind_sent" not in columns:
            self.conn.execute(
                "ALTER TABLE activities ADD COLUMN remind_sent INTEGER NOT NULL DEFAULT 0"
            )
        self.conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_activities_remind "
            "ON activities (status, remind_sent, remind_at)"
        )

    def close(self) -> None:
        self.conn.close()

    # --- settings ---------------------------------------------------------

    def get_setting(self, key: str) -> str | None:
        row = self.conn.execute(
            "SELECT value FROM settings WHERE key = ?", (key,)
        ).fetchone()
        return row["value"] if row else None

    def set_setting(self, key: str, value: str) -> None:
        self.conn.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )
        self.conn.commit()

    def delete_setting(self, key: str) -> None:
        self.conn.execute("DELETE FROM settings WHERE key = ?", (key,))
        self.conn.commit()

    # --- pending inputs ---------------------------------------------------

    def set_pending_input(
        self,
        user_id: int,
        kind: str,
        payload: dict[str, Any] | None = None,
        *,
        expires_at: datetime | None = None,
        created_at: datetime | None = None,
    ) -> None:
        created = to_utc(created_at or now_utc())
        expires = iso_utc(expires_at) if expires_at else None
        self.conn.execute(
            "INSERT INTO pending_inputs (user_id, kind, payload, expires_at, created_at) "
            "VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT(user_id) DO UPDATE SET "
            "kind = excluded.kind, payload = excluded.payload, "
            "expires_at = excluded.expires_at, created_at = excluded.created_at",
            (
                user_id,
                kind,
                json.dumps(payload or {}, ensure_ascii=False),
                expires,
                iso_utc(created),
            ),
        )
        self.conn.commit()

    def get_pending_input(self, user_id: int) -> PendingInput | None:
        row = self.conn.execute(
            "SELECT kind, payload, expires_at, created_at FROM pending_inputs WHERE user_id = ?",
            (user_id,),
        ).fetchone()
        if not row:
            return None
        try:
            payload = json.loads(row["payload"])
            if not isinstance(payload, dict):
                payload = {}
        except (TypeError, json.JSONDecodeError):
            payload = {}
        return PendingInput(
            kind=row["kind"],
            payload=payload,
            expires_at=from_iso(row["expires_at"]) if row["expires_at"] else None,
            created_at=from_iso(row["created_at"]),
        )

    def clear_pending_input(self, user_id: int) -> None:
        self.conn.execute("DELETE FROM pending_inputs WHERE user_id = ?", (user_id,))
        self.conn.commit()

    # --- activities -------------------------------------------------------

    def _row_to_activity(self, row: sqlite3.Row) -> Activity:
        return Activity(
            id=row["id"],
            kind=row["kind"],
            title=row["title"],
            day=date.fromisoformat(row["day"]),
            deadline_at=from_iso(row["deadline_at"]),
            status=row["status"],
            checkin_sent=bool(row["checkin_sent"]),
            checkin_at=from_iso(row["checkin_at"]),
            result_note=row["result_note"],
            created_at=from_iso(row["created_at"]),
            completed_at=from_iso(row["completed_at"]) if row["completed_at"] else None,
            start_at=from_iso(row["start_at"]) if row["start_at"] else None,
            remind_at=from_iso(row["remind_at"]) if row["remind_at"] else None,
            remind_sent=bool(row["remind_sent"]),
        )

    def add_activity(
        self,
        kind: str,
        title: str,
        day: date,
        deadline_at: datetime,
        *,
        checkin_at: datetime | None = None,
        start_at: datetime | None = None,
        remind_at: datetime | None = None,
        created_at: datetime | None = None,
    ) -> Activity:
        if kind not in ACTIVITY_KINDS:
            raise ValueError(f"Неизвестный тип дела: {kind}")
        if not title.strip():
            raise ValueError("Название дела не может быть пустым.")
        if start_at is not None and to_utc(start_at) >= to_utc(deadline_at):
            raise ValueError("Начало интервала должно быть раньше дедлайна.")
        if remind_at is not None and start_at is None:
            raise ValueError("Напоминание о начале требует start_at.")
        if (
            remind_at is not None
            and start_at is not None
            and to_utc(remind_at) >= to_utc(start_at)
        ):
            raise ValueError("Напоминание должно быть раньше начала интервала.")
        if remind_at is not None and to_utc(remind_at) >= to_utc(deadline_at):
            raise ValueError("Напоминание должно быть раньше дедлайна.")
        created = to_utc(created_at or now_utc())
        schedule = to_utc(checkin_at or deadline_at)
        cursor = self.conn.execute(
            "INSERT INTO activities "
            "(kind, title, day, start_at, deadline_at, status, checkin_sent, "
            "checkin_at, remind_at, created_at) "
            "VALUES (?, ?, ?, ?, ?, 'pending', 0, ?, ?, ?)",
            (
                kind,
                title.strip(),
                day.isoformat(),
                iso_utc(start_at) if start_at else None,
                iso_utc(deadline_at),
                iso_utc(schedule),
                iso_utc(remind_at) if remind_at else None,
                iso_utc(created),
            ),
        )
        self.conn.commit()
        activity = self.get_activity(cursor.lastrowid)
        if activity is None:  # pragma: no cover - защитная ветка
            raise RuntimeError("Не удалось прочитать только что созданное дело.")
        return activity

    def get_activity(self, activity_id: int) -> Activity | None:
        row = self.conn.execute(
            "SELECT * FROM activities WHERE id = ?", (activity_id,)
        ).fetchone()
        return self._row_to_activity(row) if row else None

    def get_due_checkins(self, now: datetime) -> list[Activity]:
        row = self.conn.execute(
            "SELECT * FROM activities "
            "WHERE status = 'pending' AND checkin_sent = 0 AND checkin_at <= ? "
            "ORDER BY checkin_at, id",
            (iso_utc(now),),
        ).fetchall()
        return [self._row_to_activity(item) for item in row]

    def mark_checkin_sent(self, activity_id: int) -> None:
        self.conn.execute(
            "UPDATE activities SET checkin_sent = 1 WHERE id = ?", (activity_id,)
        )
        self.conn.commit()

    def get_due_start_reminders(self, now: datetime) -> list[Activity]:
        rows = self.conn.execute(
            "SELECT * FROM activities "
            "WHERE status = 'pending' AND remind_sent = 0 "
            "AND remind_at IS NOT NULL AND remind_at <= ? "
            "ORDER BY remind_at, id",
            (iso_utc(now),),
        ).fetchall()
        return [self._row_to_activity(row) for row in rows]

    def mark_start_reminder_sent(self, activity_id: int) -> None:
        self.conn.execute(
            "UPDATE activities SET remind_sent = 1 WHERE id = ?",
            (activity_id,),
        )
        self.conn.commit()

    def complete_activity(
        self,
        activity_id: int,
        status: str,
        completed_at: datetime | None = None,
        *,
        result_note: str | None = None,
    ) -> None:
        if status not in CLOSED_STATUSES:
            raise ValueError(f"Недопустимый итоговый статус: {status}")
        when = to_utc(completed_at or now_utc())
        self.conn.execute(
            "UPDATE activities SET status = ?, completed_at = ?, result_note = ?, checkin_sent = 1 "
            "WHERE id = ?",
            (status, iso_utc(when), result_note, activity_id),
        )
        self.conn.commit()

    def reschedule_activity(
        self,
        activity_id: int,
        new_at: datetime,
        new_day: date,
    ) -> None:
        when = to_utc(new_at)
        self.conn.execute(
            "UPDATE activities SET day = ?, deadline_at = ?, checkin_at = ?, "
            "status = 'pending', checkin_sent = 0, completed_at = NULL, result_note = NULL "
            "WHERE id = ?",
            (
                new_day.isoformat(),
                iso_utc(when),
                iso_utc(when),
                activity_id,
            ),
        )
        self.conn.commit()

    def list_tasks_for_day(self, day: date) -> list[Activity]:
        rows = self.conn.execute(
            "SELECT * FROM activities WHERE day = ? ORDER BY deadline_at, id",
            (day.isoformat(),),
        ).fetchall()
        return [self._row_to_activity(row) for row in rows]

    def list_active_tasks(self) -> list[Activity]:
        rows = self.conn.execute(
            "SELECT * FROM activities WHERE status = 'pending' ORDER BY checkin_at, id"
        ).fetchall()
        return [self._row_to_activity(row) for row in rows]

    def has_active_tasks(self) -> bool:
        row = self.conn.execute(
            "SELECT 1 FROM activities WHERE status = 'pending' LIMIT 1"
        ).fetchone()
        return row is not None

    def count_active_tasks(self) -> int:
        row = self.conn.execute(
            "SELECT COUNT(*) AS count FROM activities WHERE status = 'pending'"
        ).fetchone()
        return int(row["count"])

    def shift_pending_activities(
        self,
        duration: timedelta,
        tz: ZoneInfo,
        now: datetime,
    ) -> int:
        """Сдвинуть все активные дела на время сна.

        Возвращает количество затронутых дел. Проверки после пробуждения
        срабатывают заново; дела, срок которых уже наступил, спросим сразу
        после пробуждения.
        """
        if duration.total_seconds() <= 0:
            return 0

        rows = self.conn.execute(
            "SELECT * FROM activities WHERE status = 'pending' ORDER BY id"
        ).fetchall()
        if not rows:
            return 0

        for row in rows:
            activity = self._row_to_activity(row)
            new_deadline = activity.deadline_at + duration
            new_checkin = max(activity.checkin_at + duration, now)
            new_start = (
                activity.start_at + duration if activity.start_at is not None else None
            )
            new_remind = (
                activity.remind_at + duration
                if activity.remind_at is not None
                else None
            )
            new_day = max(
                new_deadline.astimezone(tz).date(),
                now.astimezone(tz).date(),
            )
            self.conn.execute(
                "UPDATE activities SET day = ?, start_at = ?, deadline_at = ?, "
                "checkin_at = ?, remind_at = ?, checkin_sent = 0, "
                "remind_sent = 0 WHERE id = ?",
                (
                    new_day.isoformat(),
                    iso_utc(new_start) if new_start else None,
                    iso_utc(new_deadline),
                    iso_utc(new_checkin),
                    iso_utc(new_remind) if new_remind else None,
                    activity.id,
                ),
            )

        self.conn.commit()
        return len(rows)

    def expire_old_pending(
        self,
        today_local: date,
        tz: ZoneInfo,
    ) -> list[Activity]:
        """Закрыть незавершённые дела прошлых дней как невыполненные.

        Задачи, перенесённые на будущий день, не трогаем: у них day >= today.
        """
        rows = self.conn.execute(
            "SELECT * FROM activities WHERE status = 'pending' AND day < ? ORDER BY day, id",
            (today_local.isoformat(),),
        ).fetchall()
        expired: list[Activity] = []
        if not rows:
            return expired

        for row in rows:
            activity = self._row_to_activity(row)
            ended_at = end_of_local_day(activity.day, tz)
            self.conn.execute(
                "UPDATE activities SET status = 'failed', completed_at = ?, "
                "result_note = ?, checkin_sent = 1 WHERE id = ?",
                (iso_utc(ended_at), AUTO_FAIL_NOTE, activity.id),
            )
            expired.append(activity)

        self.conn.commit()
        return expired

    def count_auto_failed_on(self, day: date) -> int:
        row = self.conn.execute(
            "SELECT COUNT(*) AS count FROM activities "
            "WHERE day = ? AND status = 'failed' AND result_note = ?",
            (day.isoformat(), AUTO_FAIL_NOTE),
        ).fetchone()
        return int(row["count"])

    def closed_between(self, start: datetime, end: datetime) -> list[Activity]:
        rows = self.conn.execute(
            "SELECT * FROM activities WHERE status IN ('done', 'partial', 'failed') "
            "AND completed_at IS NOT NULL AND completed_at >= ? AND completed_at < ? "
            "ORDER BY completed_at, id",
            (iso_utc(start), iso_utc(end)),
        ).fetchall()
        return [self._row_to_activity(row) for row in rows]

    # --- journal ----------------------------------------------------------

    def add_journal(
        self,
        kind: str,
        text: str,
        *,
        activity_id: int | None = None,
        created_at: datetime | None = None,
    ) -> JournalEntry:
        if kind not in ("knowledge", "ability", "skill"):
            raise ValueError(f"Неизвестный тип записи: {kind}")
        content = text.strip()
        if not content:
            raise ValueError("Запись не может быть пустой.")
        if len(content) > MAX_JOURNAL_ENTRY_LENGTH:
            content = content[: MAX_JOURNAL_ENTRY_LENGTH - 1].rstrip() + "…"
        created = to_utc(created_at or now_utc())
        cursor = self.conn.execute(
            "INSERT INTO journal (kind, text, activity_id, created_at) VALUES (?, ?, ?, ?)",
            (kind, content, activity_id, iso_utc(created)),
        )
        self.conn.commit()
        row = self.conn.execute(
            "SELECT j.*, a.title AS activity_title FROM journal j "
            "LEFT JOIN activities a ON a.id = j.activity_id WHERE j.id = ?",
            (cursor.lastrowid,),
        ).fetchone()
        if row is None:  # pragma: no cover - защитная ветка
            raise RuntimeError("Не удалось прочитать только что созданную запись.")
        return JournalEntry(
            id=row["id"],
            kind=row["kind"],
            text=row["text"],
            activity_id=row["activity_id"],
            created_at=from_iso(row["created_at"]),
            activity_title=row["activity_title"],
        )

    def journal_between(self, start: datetime, end: datetime) -> list[JournalEntry]:
        rows = self.conn.execute(
            "SELECT j.*, a.title AS activity_title FROM journal j "
            "LEFT JOIN activities a ON a.id = j.activity_id "
            "WHERE j.created_at >= ? AND j.created_at < ? ORDER BY j.created_at, j.id",
            (iso_utc(start), iso_utc(end)),
        ).fetchall()
        return [
            JournalEntry(
                id=row["id"],
                kind=row["kind"],
                text=row["text"],
                activity_id=row["activity_id"],
                created_at=from_iso(row["created_at"]),
                activity_title=row["activity_title"],
            )
            for row in rows
        ]

    # --- reports ----------------------------------------------------------

    def record_report(
        self,
        label: str,
        period_start: datetime,
        period_end: datetime,
        file_path: str | Path,
        *,
        created_at: datetime | None = None,
    ) -> ReportRecord:
        created = to_utc(created_at or now_utc())
        cursor = self.conn.execute(
            "INSERT INTO reports (label, period_start, period_end, file_path, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (
                label,
                iso_utc(period_start),
                iso_utc(period_end),
                str(file_path),
                iso_utc(created),
            ),
        )
        self.conn.commit()
        return ReportRecord(
            id=int(cursor.lastrowid),
            label=label,
            period_start=from_iso(iso_utc(period_start)),
            period_end=from_iso(iso_utc(period_end)),
            file_path=str(file_path),
            created_at=created,
        )
