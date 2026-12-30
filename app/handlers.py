from __future__ import annotations

import logging
from datetime import datetime, timedelta

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandStart
from aiogram.types import CallbackQuery, Message

from .config import Config
from .db import Activity, Database, PendingInput
from .delivery import deliver_report
from .journal import JOURNAL_ICONS, JOURNAL_LABELS, parse_journal_text
from .keyboards import (
    journal_keyboard,
    limits_keyboard,
    more_keyboard,
    skip_learning_result_keyboard,
    sleep_keyboard,
    strength_keyboard,
    wake_now_keyboard,
)
from .keys import (
    OWNER_READY,
    SCHEDULE_INITIALIZED,
)
from .labels import KIND_ICONS, STATUS_ICONS, STATUS_LABELS
from .planner import (
    START_REMINDER_MINUTES,
    is_no_plans_text,
    parse_deadline_input,
    parse_plan_text,
)
from .presenters import (
    active_tasks_text,
    activities_created_text,
    checkin_text,
    esc,
    help_text,
    journal_menu_text,
    journal_prompt_text,
    journal_saved_text,
    learning_prompt_text,
    learning_result_prompt_text,
    learning_result_saved_text,
    limits_question_text,
    more_question_text,
    next_task_line,
    no_plans_text,
    not_sleeping_text,
    plan_format_block,
    plan_prompt_text,
    short,
    sleep_already_text,
    sleep_custom_prompt_text,
    sleep_prompt_text,
    sleep_started_text,
    sport_prompt_text,
    start_text,
    strength_question_text,
    task_list_text,
)
from .report import build_report
from .scheduler import WEEKLY_REPORT_TITLE, initialize_schedule
from .sleep import (
    announce_wake,
    finish_sleep,
    parse_sleep_input,
    sleep_until,
    start_sleep,
)
from .timeutil import (
    end_of_local_day,
    format_day,
    format_when,
    now_utc,
    previous_week_bounds,
)

logger = logging.getLogger(__name__)

_PLAN_KINDS = {
    "plan": "work",
    "add_task": "work",
    "learning_plan": "learning",
    "sport_plan": "sport",
}
_SKIP_WORDS = {"пропустить", "пропуск", "skip", "нет", "-", "—"}


class Handlers:
    def __init__(self, bot: Bot, db: Database, config: Config) -> None:
        self.bot = bot
        self.db = db
        self.config = config
        self.owner_id = config.owner_id
        self.router = Router(name="work-diary")
        self._register()

    # ------------------------------------------------------------------
    # Регистрация обработчиков
    # ------------------------------------------------------------------

    def _register(self) -> None:
        router = self.router
        router.message.register(self.cmd_start, CommandStart())
        router.message.register(self.cmd_help, Command("help"))
        router.message.register(self.cmd_plan, Command("plan"))
        router.message.register(self.cmd_today, Command("today"))
        router.message.register(self.cmd_journal, Command("journal"))
        router.message.register(self.cmd_report, Command("report"))
        router.message.register(self.cmd_cancel, Command("cancel"))
        router.message.register(self.cmd_sleep, Command("sleep"))
        router.message.register(self.cmd_wake, Command("wake"))
        router.message.register(self.cmd_knowledge, Command("knowledge"))
        router.message.register(self.cmd_ability, Command("ability"))
        router.message.register(self.cmd_skill, Command("skill"))
        # Последний обработчик сообщений: сюда попадают только не-команды
        # и неизвестные команды.
        router.message.register(self.on_text, F.text)
        router.callback_query.register(self.on_callback)

    # ------------------------------------------------------------------
    # Вспомогательные методы
    # ------------------------------------------------------------------

    def _now_local(self) -> datetime:
        return now_utc().astimezone(self.config.timezone)

    @staticmethod
    def _command_args(text: str | None) -> str:
        if not text:
            return ""
        parts = text.split(maxsplit=1)
        return parts[1] if len(parts) > 1 else ""

    async def _send(self, chat_id: int, text: str, reply_markup=None) -> None:
        await self.bot.send_message(
            chat_id=chat_id, text=text, reply_markup=reply_markup
        )

    async def _edit_or_send(
        self, callback: CallbackQuery, text: str, reply_markup=None
    ) -> None:
        message = callback.message
        if isinstance(message, Message):
            try:
                await message.edit_text(text, reply_markup=reply_markup)
                return
            except TelegramBadRequest as exc:
                logger.debug("Не удалось изменить сообщение: %s", exc)
        await self._send(self.owner_id, text, reply_markup)

    def _arm_pending(self, kind: str, payload: dict | None = None) -> None:
        now_local = self._now_local()
        if kind == "plan":
            expires = end_of_local_day(now_local.date(), self.config.timezone)
        elif kind == "learning_result":
            expires = now_local + timedelta(hours=3)
        elif kind in {"add_task", "learning_plan", "sport_plan"}:
            expires = now_local + timedelta(hours=1)
        else:
            expires = now_local + timedelta(minutes=15)
        self.db.set_pending_input(
            self.owner_id,
            kind,
            payload or {},
            expires_at=expires,
        )

    def _format_plan_errors(self, result) -> str:
        lines = ["❌ <b>Не смог разобрать список:</b>", ""]
        for error in result.errors:
            if error.line_no:
                lines.append(
                    f"• строка {error.line_no}: «{esc(short(error.line, 80))}» — {esc(error.reason)}"
                )
            else:
                lines.append(f"• {esc(error.reason)}")
        lines.extend(
            [
                "",
                "Формат — одно дело в строке:",
                f"<pre>{plan_format_block()}</pre>",
                "Пришли исправленный список. Пока ничего не добавлено.",
            ]
        )
        return "\n".join(lines)

    def _journal_kind_from_payload(self, payload: dict) -> str:
        kind = payload.get("journal_kind")
        if kind in {"knowledge", "ability", "skill"}:
            return kind
        return "knowledge"

    async def _send_more_question(
        self, chat_id: int, activity: Activity | None = None
    ) -> None:
        if activity is None:
            await self._send(
                chat_id, more_question_text(), more_keyboard(0, retry=False)
            )
        else:
            await self._send(
                chat_id,
                more_question_text(activity.title),
                more_keyboard(activity.id, retry=True),
            )

    async def _continue_after_closed(self, chat_id: int) -> None:
        active = self.db.list_active_tasks()
        if active:
            await self._send(chat_id, next_task_line(active[0], self.config.timezone))
        else:
            await self._send_more_question(chat_id)

    async def _send_no_plans(self, chat_id: int) -> None:
        if self.db.has_active_tasks():
            tasks = self.db.list_active_tasks()
            await self._send(
                chat_id,
                "Понял, новых планов нет.\n\n"
                + active_tasks_text(tasks, self.config.timezone),
            )
        else:
            await self._send(
                chat_id,
                no_plans_text() + "\n\n" + strength_question_text(),
                strength_keyboard(),
            )

    # ------------------------------------------------------------------
    # Команды
    # ------------------------------------------------------------------

    async def cmd_start(self, message: Message) -> None:
        self.db.clear_pending_input(self.owner_id)
        now_local = self._now_local()
        if self.db.get_setting(SCHEDULE_INITIALIZED) != "1":
            initialize_schedule(self.db, now_local, self.config)
        self.db.set_setting(OWNER_READY, "1")
        await message.answer(start_text(self.config))

    async def cmd_help(self, message: Message) -> None:
        await message.answer(help_text(self.config))

    async def cmd_plan(self, message: Message) -> None:
        args = self._command_args(message.text)
        if args:
            self.db.clear_pending_input(self.owner_id)
            await self._process_plan_input(self.owner_id, args, "plan")
            return

        self.db.clear_pending_input(self.owner_id)
        self._arm_pending("plan")
        await message.answer(plan_prompt_text())

    async def cmd_today(self, message: Message) -> None:
        now_local = self._now_local()
        tasks = self.db.list_tasks_for_day(now_local.date())
        text = task_list_text(tasks, now_local.date(), self.config.timezone)
        until = sleep_until(self.db)
        if until is not None:
            text = (
                f"🌙 Сейчас сон до "
                f"{format_when(until.astimezone(self.config.timezone), now_local)}.\n\n"
                + text
            )
        await message.answer(text)

    async def cmd_journal(self, message: Message) -> None:
        self.db.clear_pending_input(self.owner_id)
        await message.answer(journal_menu_text(), reply_markup=journal_keyboard())

    async def cmd_cancel(self, message: Message) -> None:
        self.db.clear_pending_input(self.owner_id)
        await message.answer("Отменил текущий ввод. /plan — план, /journal — дневник.")

    async def cmd_sleep(self, message: Message) -> None:
        args = self._command_args(message.text)
        self.db.clear_pending_input(self.owner_id)
        if args:
            await self._process_sleep_input(args)
        else:
            await self._show_sleep_prompt()

    async def cmd_wake(self, message: Message) -> None:
        self.db.clear_pending_input(self.owner_id)
        now = now_utc()
        now_local = now.astimezone(self.config.timezone)
        outcome = finish_sleep(self.db, self.config.timezone, now)
        if outcome is None:
            await message.answer(not_sleeping_text())
            return
        await announce_wake(
            self.bot,
            self.db,
            self.config,
            now_local,
            outcome,
        )

    async def _show_sleep_prompt(self) -> None:
        now = now_utc()
        now_local = now.astimezone(self.config.timezone)
        until = sleep_until(self.db)
        if until is not None:
            await self._send(
                self.owner_id,
                sleep_already_text(
                    until.astimezone(self.config.timezone),
                    now_local,
                ),
            )
            return
        self._arm_pending("sleep")
        await self._send(
            self.owner_id,
            sleep_prompt_text(),
            sleep_keyboard(),
        )

    async def _begin_sleep(
        self,
        wake_at: datetime,
        *,
        now: datetime | None = None,
        callback: CallbackQuery | None = None,
    ) -> bool:
        now = now or now_utc()
        now_local = now.astimezone(self.config.timezone)
        until = sleep_until(self.db)
        if until is not None:
            text = sleep_already_text(
                until.astimezone(self.config.timezone),
                now_local,
            )
            if callback is not None:
                await self._edit_or_send(callback, text)
            else:
                await self._send(self.owner_id, text)
            return False

        active_count = self.db.count_active_tasks()
        start_sleep(self.db, now, wake_at)
        self.db.clear_pending_input(self.owner_id)
        text = sleep_started_text(
            wake_at.astimezone(self.config.timezone),
            now_local,
            active_count,
        )
        if callback is not None:
            await self._edit_or_send(callback, text, wake_now_keyboard())
        else:
            await self._send(self.owner_id, text, wake_now_keyboard())
        return True

    async def _process_sleep_input(self, text: str) -> None:
        now = now_utc()
        now_local = now.astimezone(self.config.timezone)
        until = sleep_until(self.db)
        if until is not None:
            self.db.clear_pending_input(self.owner_id)
            await self._send(
                self.owner_id,
                sleep_already_text(
                    until.astimezone(self.config.timezone),
                    now_local,
                ),
            )
            return

        wake_at, error = parse_sleep_input(
            text,
            now_local,
            self.config.morning_time,
        )
        if wake_at is None:
            self._arm_pending("sleep")
            await self._send(
                self.owner_id,
                f"Не получилось: {error or 'не понял время'}.\n\n"
                + sleep_custom_prompt_text(),
            )
            return

        self.db.clear_pending_input(self.owner_id)
        await self._begin_sleep(wake_at, now=now)

    async def cmd_report(self, message: Message) -> None:
        now_local = self._now_local()
        start_local, end_local = previous_week_bounds(now_local)
        try:
            report = build_report(
                self.db,
                start_local=start_local,
                end_exclusive_local=end_local,
                reports_dir=self.config.reports_dir,
                title=WEEKLY_REPORT_TITLE,
                tz=self.config.timezone,
                now=now_utc(),
            )
            await deliver_report(self.bot, self.owner_id, report)
        except Exception:
            logger.exception("Не удалось собрать отчёт по команде /report")
            await message.answer(
                "⚠️ Не получилось собрать отчёт. Попробуй ещё раз чуть позже."
            )

    async def _cmd_journal_entry(self, message: Message, kind: str) -> None:
        args = self._command_args(message.text)
        if not args:
            self.db.clear_pending_input(self.owner_id)
            self._arm_pending("journal", {"journal_kind": kind})
            await message.answer(journal_prompt_text(kind))
            return

        self.db.clear_pending_input(self.owner_id)
        entry = self.db.add_journal(kind, args)
        await message.answer(journal_saved_text(kind, entry.text))

    async def cmd_knowledge(self, message: Message) -> None:
        await self._cmd_journal_entry(message, "knowledge")

    async def cmd_ability(self, message: Message) -> None:
        await self._cmd_journal_entry(message, "ability")

    async def cmd_skill(self, message: Message) -> None:
        await self._cmd_journal_entry(message, "skill")

    # ------------------------------------------------------------------
    # Текстовый ввод (состояния хранятся в SQLite)
    # ------------------------------------------------------------------

    async def on_text(self, message: Message) -> None:
        text = message.text or ""
        if text.startswith("/"):
            await message.answer(
                "Неизвестная команда. Список команд — /help. "
                "Планы: /plan, дневник: /journal."
            )
            return

        pending = self.db.get_pending_input(self.owner_id)
        if pending is None:
            await message.answer(
                "Не понял сообщение. Обычно я жду ответа на конкретный вопрос — "
                "кнопки под ним. /plan — план на день, /journal — дневник, /help — помощь."
            )
            return

        now = now_utc()
        if pending.expires_at and pending.expires_at <= now:
            self.db.clear_pending_input(self.owner_id)
            await message.answer(
                "Время для ответа истекло. Если нужно, начни заново: "
                "/plan или /journal."
            )
            return

        if pending.kind in _PLAN_KINDS:
            await self._process_plan_input(self.owner_id, text, pending.kind)
            return
        if pending.kind == "reschedule":
            await self._process_reschedule(text, pending)
            return
        if pending.kind == "journal":
            await self._process_journal_input(text, pending)
            return
        if pending.kind == "sleep":
            await self._process_sleep_input(text)
            return
        if pending.kind == "learning_result":
            await self._process_learning_result(text, pending)
            return

        self.db.clear_pending_input(self.owner_id)
        await message.answer(
            "Состояние ввода устарело. Начни заново: /plan или /journal."
        )

    async def _process_plan_input(
        self,
        chat_id: int,
        text: str,
        pending_kind: str,
    ) -> None:
        if pending_kind == "plan" and is_no_plans_text(text):
            self.db.clear_pending_input(self.owner_id)
            await self._send_no_plans(chat_id)
            return

        now = now_utc()
        now_local = now.astimezone(self.config.timezone)
        result = parse_plan_text(text, now_local)
        if not result.ok:
            self._arm_pending(pending_kind)
            await self._send(chat_id, self._format_plan_errors(result))
            return

        kind = _PLAN_KINDS[pending_kind]
        added = self.db.has_active_tasks()
        self.db.clear_pending_input(self.owner_id)

        created: list[Activity] = []
        for item in result.items:
            remind_at = None
            if item.start is not None:
                candidate = item.start - timedelta(minutes=START_REMINDER_MINUTES)
                if candidate >= now_local:
                    remind_at = candidate
            created.append(
                self.db.add_activity(
                    kind,
                    item.title,
                    item.deadline.date(),
                    item.deadline,
                    start_at=item.start,
                    remind_at=remind_at,
                    created_at=now,
                )
            )

        await self._send(
            chat_id,
            activities_created_text(
                created,
                self.config.timezone,
                kind=kind,
                added=added,
            ),
        )

    async def _process_reschedule(self, text: str, pending: PendingInput) -> None:
        activity_id = pending.payload.get("activity_id")
        if not isinstance(activity_id, int):
            self.db.clear_pending_input(self.owner_id)
            await self._send(
                self.owner_id,
                "Не понял, какое дело переносить. Нажми «Другое время» ещё раз.",
            )
            return

        activity = self.db.get_activity(activity_id)
        if activity is None:
            self.db.clear_pending_input(self.owner_id)
            await self._send(self.owner_id, "Не нашёл это дело.")
            return
        if activity.status != "pending":
            self.db.clear_pending_input(self.owner_id)
            await self._send(
                self.owner_id,
                f"Дело уже закрыто: {STATUS_LABELS.get(activity.status, activity.status)}.",
            )
            return

        now_local = self._now_local()
        new_at, error = parse_deadline_input(text, now_local)
        if new_at is None:
            self._arm_pending("reschedule", {"activity_id": activity.id})
            await self._send(
                self.owner_id,
                f"Не получилось: {error or 'не понял время'}.\n"
                "Напиши, например, «16:30» или «+30».",
            )
            return

        self.db.clear_pending_input(self.owner_id)
        new_day = new_at.astimezone(self.config.timezone).date()
        self.db.reschedule_activity(activity.id, new_at, new_day)
        when = new_at.astimezone(self.config.timezone)
        await self._send(
            self.owner_id,
            f"⏱ Вернусь к «{esc(activity.title)}» — {self._when_label(when)}.",
        )

    async def _process_journal_input(self, text: str, pending: PendingInput) -> None:
        if not text.strip():
            await self._send(self.owner_id, "Пустая запись. Напиши текст или /cancel.")
            return
        kind = self._journal_kind_from_payload(pending.payload)
        self.db.clear_pending_input(self.owner_id)
        entry = self.db.add_journal(kind, text)
        await self._send(self.owner_id, journal_saved_text(kind, entry.text))

    async def _process_learning_result(self, text: str, pending: PendingInput) -> None:
        if text.strip().lower().rstrip(".!") in _SKIP_WORDS:
            self.db.clear_pending_input(self.owner_id)
            await self._send(self.owner_id, "Хорошо, пропустил запись в дневник.")
            await self._continue_after_closed(self.owner_id)
            return

        parsed = parse_journal_text(text)
        if parsed.error:
            await self._send(
                self.owner_id,
                f"Не смог разобрать запись: {esc(parsed.error)}\n"
                "Пришли так:\n"
                "<code>Знание: ...\nУмение: ...\nНавык: ...</code>\n"
                "Или нажми «Пропустить».",
            )
            return

        activity_id = pending.payload.get("activity_id")
        if not isinstance(activity_id, int):
            activity_id = None

        self.db.clear_pending_input(self.owner_id)
        entries = [
            self.db.add_journal(
                draft.kind,
                draft.text,
                activity_id=activity_id,
                created_at=now_utc(),
            )
            for draft in parsed.entries
        ]
        await self._send(self.owner_id, learning_result_saved_text(entries))
        await self._continue_after_closed(self.owner_id)

    def _when_label(self, value: datetime) -> str:
        now_local = self._now_local()
        if value.date() == now_local.date():
            return f"сегодня в {value.strftime('%H:%M')}"
        if value.date() == now_local.date() + timedelta(days=1):
            return f"завтра в {value.strftime('%H:%M')}"
        return f"{format_day(value.date(), include_year=False)} в {value.strftime('%H:%M')}"

    # ------------------------------------------------------------------
    # Callback-кнопки
    # ------------------------------------------------------------------

    async def on_callback(self, callback: CallbackQuery) -> None:
        if not callback.data:
            await callback.answer()
            return

        data = callback.data
        is_skip = data.startswith("jr:skip:")
        pending = self.db.get_pending_input(self.owner_id)
        if not is_skip:
            self.db.clear_pending_input(self.owner_id)

        await callback.answer()
        parts = data.split(":")

        try:
            if parts[0] == "a" and len(parts) == 3:
                await self._cb_activity(callback, parts[1], int(parts[2]))
            elif parts[0] == "more" and len(parts) == 3:
                await self._cb_more(callback, parts[1] == "yes", int(parts[2]))
            elif parts[0] == "st" and len(parts) == 2:
                await self._cb_strength(callback, parts[1] == "yes")
            elif parts[0] == "lim" and len(parts) == 2:
                await self._cb_limits(callback, parts[1] == "yes")
            elif parts[0] == "j" and len(parts) == 2:
                await self._cb_journal(callback, parts[1])
            elif parts[0] == "jr" and len(parts) == 3 and parts[1] == "skip":
                await self._cb_skip_result(callback, int(parts[2]), pending)
            elif parts[0] == "slp" and len(parts) == 2:
                await self._cb_sleep(callback, parts[1])
            elif parts[0] == "plan" and len(parts) == 2 and parts[1] == "none":
                await self._cb_no_plans(callback)
            else:
                await self._send(
                    self.owner_id, "Неизвестная кнопка. /help — список команд."
                )
        except ValueError:
            logger.warning("Некорректные данные кнопки: %s", data)
            await self._send(
                self.owner_id, "Неизвестная кнопка. /help — список команд."
            )

    async def _cb_activity(
        self, callback: CallbackQuery, action: str, activity_id: int
    ) -> None:
        activity = self.db.get_activity(activity_id)
        if activity is None:
            await self._send(self.owner_id, "Не нашёл это дело.")
            return

        if action in {"snooze", "resched"}:
            await self._cb_activity_reschedule(callback, activity, action)
            return

        status_by_action = {
            "done": "done",
            "part": "partial",
            "fail": "failed",
        }
        status = status_by_action.get(action)
        if status is None:
            await self._send(self.owner_id, "Неизвестное действие с делом.")
            return
        if activity.status != "pending":
            await self._send(
                self.owner_id,
                f"Это дело уже закрыто: {STATUS_LABELS.get(activity.status, activity.status)}.",
            )
            return

        now = now_utc()
        self.db.complete_activity(activity.id, status, now)
        footer = f"<b>Итог:</b> {STATUS_ICONS[status]} {STATUS_LABELS[status]}"
        await self._edit_or_send(
            callback,
            checkin_text(activity, self.config.timezone) + "\n\n" + footer,
        )

        if status == "done":
            if activity.kind == "learning":
                self._arm_pending("learning_result", {"activity_id": activity.id})
                await self._send(
                    self.owner_id,
                    learning_result_prompt_text(),
                    skip_learning_result_keyboard(activity.id),
                )
            else:
                await self._continue_after_closed(self.owner_id)
        else:
            await self._send_more_question(self.owner_id, activity)

    async def _cb_activity_reschedule(
        self,
        callback: CallbackQuery,
        activity: Activity,
        action: str,
    ) -> None:
        if activity.status != "pending":
            await self._send(
                self.owner_id,
                f"Это дело уже закрыто: {STATUS_LABELS.get(activity.status, activity.status)}.",
            )
            return

        now = now_utc()
        new_at = now + timedelta(minutes=30)
        new_day = new_at.astimezone(self.config.timezone).date()
        self.db.reschedule_activity(activity.id, new_at, new_day)

        icon = KIND_ICONS.get(activity.kind, "📌")

        if action == "snooze":
            when = self._when_label(new_at.astimezone(self.config.timezone))
            await self._edit_or_send(
                callback,
                f"⏰ <b>Проверка перенесена</b> — {when}.\n\n"
                f"{icon} {esc(activity.title)}",
            )
            return

        self._arm_pending("reschedule", {"activity_id": activity.id})
        await self._edit_or_send(
            callback,
            "📅 <b>Перенос</b>\n\n"
            f"{icon} {esc(activity.title)}\n\n"
            "Напиши новое время: <b>16:30</b> или <b>+30</b>.",
        )

    async def _cb_more(
        self, callback: CallbackQuery, yes: bool, activity_id: int
    ) -> None:
        if not yes:
            await self._edit_or_send(callback, "Есть что делать? — <b>Нет</b>.")
            if self.db.has_active_tasks():
                await self._send(
                    self.owner_id,
                    active_tasks_text(
                        self.db.list_active_tasks(),
                        self.config.timezone,
                    ),
                )
            else:
                await self._send(
                    self.owner_id,
                    strength_question_text(),
                    strength_keyboard(),
                )
            return

        if activity_id == 0:
            await self._edit_or_send(callback, "Есть что делать? — <b>Да</b>.")
            self._arm_pending("add_task")
            await self._send(
                self.owner_id,
                "Делать дела. Что будешь делать и к какому времени?\n\n"
                "Пришли: <b>дело — 14:30</b>.",
            )
            return

        activity = self.db.get_activity(activity_id)
        if activity is None:
            await self._edit_or_send(callback, "Дело не найдено.")
            return
        if activity.status == "done":
            await self._edit_or_send(callback, "Дело уже сделано.")
            return
        if activity.status == "pending":
            await self._edit_or_send(callback, "Это дело уже в работе.")
            return

        now = now_utc()
        new_at = now + timedelta(minutes=30)
        new_day = new_at.astimezone(self.config.timezone).date()
        self.db.reschedule_activity(activity.id, new_at, new_day)
        self._arm_pending("reschedule", {"activity_id": activity.id})

        when = self._when_label(new_at.astimezone(self.config.timezone))
        await self._edit_or_send(
            callback,
            more_question_text(activity.title) + " — <b>Да</b>.",
        )
        await self._send(
            self.owner_id,
            "Делать дела. "
            f"Вернусь к «{esc(activity.title)}» {when}. "
            "Если нужно другое время, напиши его сейчас: <b>16:30</b> или <b>+30</b>.",
        )

    async def _cb_strength(self, callback: CallbackQuery, yes: bool) -> None:
        await self._edit_or_send(
            callback,
            "Есть силы? — " + ("<b>Да</b>." if yes else "<b>Нет</b>."),
        )
        if yes:
            await self._send(
                self.owner_id,
                limits_question_text(),
                limits_keyboard(),
            )
        else:
            await self._show_sleep_prompt()

    async def _cb_limits(self, callback: CallbackQuery, yes: bool) -> None:
        await self._edit_or_send(
            callback,
            "Есть ограничения (по месту)? — "
            + ("<b>Да</b>." if yes else "<b>Нет</b>."),
        )
        if yes:
            self._arm_pending("learning_plan")
            await self._send(self.owner_id, learning_prompt_text())
        else:
            self._arm_pending("sport_plan")
            await self._send(self.owner_id, sport_prompt_text())

    async def _cb_journal(self, callback: CallbackQuery, kind: str) -> None:
        if kind not in {"knowledge", "ability", "skill"}:
            await self._send(self.owner_id, "Неизвестный тип записи.")
            return
        label = JOURNAL_LABELS[kind]
        icon = JOURNAL_ICONS[kind]
        await self._edit_or_send(callback, f"Дневник: выбрано — {icon} <b>{label}</b>.")
        self._arm_pending("journal", {"journal_kind": kind})
        await self._send(self.owner_id, journal_prompt_text(kind))

    async def _cb_skip_result(
        self,
        callback: CallbackQuery,
        activity_id: int,
        pending: PendingInput | None,
    ) -> None:
        if (
            pending is None
            or pending.kind != "learning_result"
            or pending.payload.get("activity_id") != activity_id
        ):
            return
        self.db.clear_pending_input(self.owner_id)
        await self._edit_or_send(
            callback,
            "Обучение завершено. Запись в дневник пропущена.",
        )
        await self._continue_after_closed(self.owner_id)

    async def _cb_no_plans(self, callback: CallbackQuery) -> None:
        await self._edit_or_send(callback, "Планы на сегодня: без новых дел.")
        if self.db.has_active_tasks():
            await self._send(
                self.owner_id,
                active_tasks_text(self.db.list_active_tasks(), self.config.timezone),
            )
        else:
            await self._send(
                self.owner_id,
                strength_question_text(),
                strength_keyboard(),
            )

    async def _cb_sleep(self, callback: CallbackQuery, action: str) -> None:
        if action == "wake":
            now = now_utc()
            now_local = now.astimezone(self.config.timezone)
            outcome = finish_sleep(self.db, self.config.timezone, now)
            if outcome is None:
                await self._edit_or_send(callback, not_sleeping_text())
                return
            await self._edit_or_send(callback, "⏰ Встаю…")
            await announce_wake(
                self.bot,
                self.db,
                self.config,
                now_local,
                outcome,
            )
            return

        if action == "custom":
            now_local = now_utc().astimezone(self.config.timezone)
            until = sleep_until(self.db)
            if until is not None:
                await self._edit_or_send(
                    callback,
                    sleep_already_text(
                        until.astimezone(self.config.timezone),
                        now_local,
                    ),
                )
                return
            self._arm_pending("sleep")
            await self._edit_or_send(callback, sleep_custom_prompt_text())
            return

        minutes = {"30": 30, "60": 60, "120": 120}.get(action)
        if minutes is None:
            await self._send(self.owner_id, "Неизвестный вариант сна.")
            return

        now = now_utc()
        await self._begin_sleep(
            now + timedelta(minutes=minutes),
            now=now,
            callback=callback,
        )
