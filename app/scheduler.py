from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, timedelta
from typing import Any

from .config import Config
from .db import Database
from .delivery import deliver_report
from .keyboards import checkin_keyboard
from .keys import (
    LAST_MORNING_DATE,
    LAST_WEEKLY_KEY,
    OWNER_READY,
    SCHEDULE_INITIALIZED,
)
from .presenters import checkin_text, start_reminder_text
from .reminders import morning_due, send_morning_prompt
from .report import build_report
from .sleep import announce_wake, finish_sleep, sleep_until
from .timeutil import (
    latest_due_week_key,
    now_utc,
    week_bounds_for_key,
    weekly_due_key,
)

logger = logging.getLogger(__name__)

WEEKLY_REPORT_TITLE = "Недельный отчёт"


def initialize_schedule(db: Database, now_local: datetime, config: Config) -> None:
    """Запомнить, что уже «прошло» к моменту знакомства с ботом.

    Благодаря этому первый запуск не присылает отчёт за прошлую неделю и не
    будит пользователя посреди дня утренним вопросом.
    """
    last_morning = now_local.date()
    if now_local.time() < config.morning_time:
        last_morning -= timedelta(days=1)
    db.set_setting(LAST_MORNING_DATE, last_morning.isoformat())
    baseline_week = latest_due_week_key(now_local, config.weekly_report_time)
    if now_local.weekday() == 0 and now_local.time() < config.weekly_report_time:
        # Понедельник до времени отчёта: ближайший отчёт был бы за неделю,
        # которая закончилась ещё до знакомства с ботом. Пропускаем его;
        # при желании пользователь может запросить его вручную через /report.
        baseline_week = now_local.date() - timedelta(days=7)
    db.set_setting(LAST_WEEKLY_KEY, baseline_week.isoformat())
    db.set_setting(SCHEDULE_INITIALIZED, "1")


class Scheduler:
    def __init__(
        self,
        bot: Any,
        db: Database,
        config: Config,
        *,
        poll_seconds: float = 10.0,
        retry_seconds: float = 60.0,
    ) -> None:
        self.bot = bot
        self.db = db
        self.config = config
        self.poll_seconds = poll_seconds
        self.retry_seconds = retry_seconds
        self._task: asyncio.Task[None] | None = None
        self._retry_at: dict[str, datetime] = {}

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self.run(), name="work-diary-scheduler")

    async def stop(self) -> None:
        if self._task is None:
            return
        self._task.cancel()
        try:
            await self._task
        except asyncio.CancelledError:
            pass
        self._task = None

    async def run(self) -> None:
        while True:
            now = now_utc()
            try:
                await self.tick(now)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Ошибка в планировщике")
            await asyncio.sleep(self.poll_seconds)

    def _can_try(self, key: str, now: datetime) -> bool:
        retry_at = self._retry_at.get(key)
        return retry_at is None or now >= retry_at

    def _failed(self, key: str, now: datetime) -> None:
        self._retry_at[key] = now + timedelta(seconds=self.retry_seconds)

    def _succeeded(self, key: str) -> None:
        self._retry_at.pop(key, None)

    async def tick(self, now: datetime) -> None:
        if self.db.get_setting(OWNER_READY) != "1":
            return

        now_local = now.astimezone(self.config.timezone)
        if self.db.get_setting(SCHEDULE_INITIALIZED) != "1":
            initialize_schedule(self.db, now_local, self.config)

        until = sleep_until(self.db)
        if until is not None:
            if now < until:
                return
            outcome = finish_sleep(self.db, self.config.timezone, now)
            if outcome is not None:
                try:
                    await announce_wake(
                        self.bot,
                        self.db,
                        self.config,
                        now_local,
                        outcome,
                    )
                except Exception:
                    logger.exception("Не удалось сообщить о пробуждении")

        self.db.expire_old_pending(now_local.date(), self.config.timezone)

        await self._tick_morning(now, now_local)
        await self._tick_start_reminders(now)
        await self._tick_checkins(now)
        await self._tick_weekly(now, now_local)

    async def _tick_morning(self, now: datetime, now_local: datetime) -> None:
        if not morning_due(self.db, now_local, self.config):
            return

        today = now_local.date()
        key = f"morning:{today.isoformat()}"
        if not self._can_try(key, now):
            return

        try:
            await send_morning_prompt(self.bot, self.db, self.config, now_local)
        except Exception:
            logger.exception("Не удалось отправить утренний вопрос")
            self._failed(key, now)
            return

        self._succeeded(key)

    async def _tick_checkins(self, now: datetime) -> None:
        due = self.db.get_due_checkins(now)
        grace = timedelta(minutes=self.config.checkin_grace_minutes)

        for activity in due:
            age = now - activity.checkin_at
            if age > grace:
                # Бот был выключен слишком долго. Не спамим старым вопросом,
                # но и не теряем дело: в полночь оно закроется как невыполненное.
                self.db.mark_checkin_sent(activity.id)
                logger.info(
                    "Пропущен старый check-in #%s (%s), опоздание %s",
                    activity.id,
                    activity.title,
                    age,
                )
                continue

            key = f"task:{activity.id}"
            if not self._can_try(key, now):
                continue

            late = age > timedelta(minutes=5)
            try:
                await self.bot.send_message(
                    chat_id=self.config.owner_id,
                    text=checkin_text(activity, self.config.timezone, late=late),
                    reply_markup=checkin_keyboard(activity.id),
                )
            except Exception:
                logger.exception("Не удалось отправить проверку дела #%s", activity.id)
                self._failed(key, now)
                continue

            self.db.mark_checkin_sent(activity.id)
            self._succeeded(key)

    async def _tick_start_reminders(self, now: datetime) -> None:
        due = self.db.get_due_start_reminders(now)
        for activity in due:
            if activity.start_at is None or now >= activity.start_at:
                self.db.mark_start_reminder_sent(activity.id)
                continue

            key = f"remind:{activity.id}"
            if not self._can_try(key, now):
                continue

            try:
                await self.bot.send_message(
                    chat_id=self.config.owner_id,
                    text=start_reminder_text(activity, self.config.timezone),
                )
            except Exception:
                logger.exception(
                    "Не удалось отправить напоминание о начале дела #%s",
                    activity.id,
                )
                self._failed(key, now)
                continue

            self.db.mark_start_reminder_sent(activity.id)
            self._succeeded(key)

    async def _tick_weekly(self, now: datetime, now_local: datetime) -> None:
        due_key = weekly_due_key(now_local, self.config.weekly_report_time)
        if due_key is None:
            return

        last_raw = self.db.get_setting(LAST_WEEKLY_KEY)
        if last_raw:
            try:
                if due_key <= date.fromisoformat(last_raw):
                    return
            except ValueError:
                logger.warning("Повреждён ключ LAST_WEEKLY_KEY=%r", last_raw)

        key = f"weekly:{due_key.isoformat()}"
        if not self._can_try(key, now):
            return

        start_local, end_local = week_bounds_for_key(due_key, self.config.timezone)
        try:
            report = build_report(
                self.db,
                start_local=start_local,
                end_exclusive_local=end_local,
                reports_dir=self.config.reports_dir,
                title=WEEKLY_REPORT_TITLE,
                tz=self.config.timezone,
                now=now,
            )
            await deliver_report(self.bot, self.config.owner_id, report)
        except Exception:
            logger.exception("Не удалось отправить недельный отчёт за %s", due_key)
            self._failed(key, now)
            return

        self.db.set_setting(LAST_WEEKLY_KEY, due_key.isoformat())
        self._succeeded(key)
