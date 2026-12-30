from __future__ import annotations

from datetime import date, datetime
from html import escape
from zoneinfo import ZoneInfo

from .config import Config
from .journal import JOURNAL_ICONS, JOURNAL_KINDS, JOURNAL_LABELS
from .labels import KIND_ICONS, STATUS_ICONS
from .timeutil import format_day, format_when


def esc(value: object) -> str:
    return escape(str(value), quote=False)


def short(value: str, limit: int = 140) -> str:
    cleaned = " ".join(value.split())
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: limit - 1].rstrip() + "…"


def _schedule(config: Config) -> str:
    return f"в {config.morning_time.strftime('%H:%M')}"


def plan_format_block() -> str:
    return "Сделать отчёт — 11:00\nСозвон с командой — 14:00–15:00\n16:00 Сходить в зал"


def start_text(config: Config) -> str:
    return (
        "👋 <b>Привет! Я твой рабочий дневник.</b>\n\n"
        f"Каждый день {_schedule(config)} спрашиваю планы. В дедлайны пишу "
        "<b>«Как результаты?»</b> и веду дальше по алгоритму: делать дела, "
        "проверять силы, ограничения, обучение или спорт.\n\n"
        "По понедельникам в "
        f"<b>{config.weekly_report_time.strftime('%H:%M')}</b> присылаю отчёт "
        "за прошлую неделю: сделанные дела, знания, умения и навыки. "
        "Таблица приходит файлом Excel.\n\n"
        "<b>Команды</b>\n"
        "/plan — составить или дополнить план на сегодня\n"
        "/today — дела на сегодня\n"
        "/journal — записать знание, умение или навык\n"
        "/sleep — поставить таймер сна и вернуться к делам после пробуждения\n"
        "/wake — проснуться раньше времени\n"
        "/report — недельный отчёт\n"
        "/help — правила и форматы\n\n"
        "Начать сейчас: /plan."
    )


def help_text(config: Config) -> str:
    tz_line = config.timezone_name
    return (
        "<b>Как я работаю</b>\n\n"
        f"<b>Утро.</b> В {config.morning_time.strftime('%H:%M')} присылаю вопрос о планах. "
        "Пришли список — одно дело в строке, у каждого обязателен дедлайн:\n"
        f"<pre>{plan_format_block()}</pre>\n"
        "<b>Дедлайны.</b> В назначенное время спрашиваю «Как результаты?». "
        "Можно отметить «Сделано», «Частично» или «Не сделано», перенести на 30 минут "
        "или указать новое время. Для интервала, например "
        "<code>14:00–15:00</code>, за 15 минут до начала пришлю напоминание, "
        "а в конце спрошу результаты.\n\n"
        "<b>Если дела закончились.</b> Спрашиваю «Есть что делать?». Если нет — "
        "«Есть силы?». Нет сил → «Спать»: предложу выбрать время сна. Есть силы → "
        "«Есть ограничения (по месту)?». "
        "Да → обучение. Нет → спорт.\n\n"
        "<b>Сон.</b> Во время сна напоминания не приходят, а дедлайны, проверки "
        "и напоминания о начале активных дел сдвигаются на время сна. "
        "Время можно выбрать кнопкой или написать: "
        "<code>30</code>, <code>+45</code>, <code>1 час</code>, <code>16:30</code>, "
        "<code>07:00</code>. После пробуждения я напишу и вернусь к делам. "
        "Встать раньше: /wake.\n\n"
        "<b>Вне режима сна, если дело не закрыто к концу дня</b>, я записываю его "
        "как невыполненное. "
        "Новые планы на следующий день можно добавить через /plan.\n\n"
        "<b>Дневник</b>\n"
        "📚 <b>Знание</b> — что нового узнал(а).\n"
        "🛠 <b>Умение</b> — узнал(а) и закрепил(а) на практике.\n"
        "🏆 <b>Навык</b> — отработал(а) до должного уровня.\n"
        "Записи можно добавлять командой /journal или сразу: "
        "<code>/knowledge текст</code>, <code>/ability текст</code>, "
        "<code>/skill текст</code>. После завершения обучения я сам предложу "
        "записать результат в дневник.\n\n"
        "<b>Недельный отчёт</b>\n"
        "Приходит по понедельникам в "
        f"{config.weekly_report_time.strftime('%H:%M')} за прошлую неделю. "
        "Внутри: сделанные дела, знания, умения, навыки и Excel-таблица. "
        "Посмотреть отчёт в любой момент: /report.\n\n"
        "<b>Команды</b>\n"
        "/plan — добавить дела на сегодня\n"
        "/today — список дел на сегодня\n"
        "/journal — меню дневника\n"
        "/knowledge, /ability, /skill — быстрая запись\n"
        "/sleep — уйти в сон на время\n"
        "/wake — проснуться раньше времени\n"
        "/report — отчёт за прошлую неделю\n"
        "/cancel — отменить текущий ввод\n\n"
        f"Часовой пояс: <code>{esc(tz_line)}</code>."
    )


def morning_text(config: Config, auto_failed_yesterday: int = 0) -> str:
    warning = ""
    if auto_failed_yesterday:
        warning = (
            "\n\n⚠️ Вчера осталось без отчёта: "
            f"{auto_failed_yesterday}. Записал как невыполненное."
        )
    return (
        "☀️ <b>Доброе утро!</b>\n"
        f"<b>{config.morning_time.strftime('%H:%M')}</b> — время планов.\n\n"
        "Что сегодня в планах? Пришли списком, у каждого дела должен быть дедлайн.\n\n"
        "Формат — одно дело в строке:\n"
        f"<pre>{plan_format_block()}</pre>"
        f"{warning}\n\n"
        "Если планов нет, нажми «Без планов»."
    )


def plan_prompt_text() -> str:
    return (
        "✍️ <b>План на день</b>\n\n"
        "Пришли дела списком — одно в строке, с дедлайном или интервалом. "
        "Новые дела добавятся к уже запланированным.\n\n"
        f"<pre>{plan_format_block()}</pre>"
    )


def activities_created_text(
    activities: list,
    tz: ZoneInfo,
    *,
    kind: str,
    added: bool = True,
) -> str:
    if kind == "work":
        title = "✅ Добавил дела:" if added else "✅ Записал дела на сегодня:"
    elif kind == "learning":
        title = "📚 Записал обучение:"
    else:
        title = "🏃 Записал спорт:"
    lines = [title]
    for activity in activities:
        lines.append(
            f"• <b>{activity_time_label(activity, tz)}</b> — {esc(activity.title)}"
        )
    if kind == "work":
        lines.append("\nБуду спрашивать «Как результаты?» в дедлайны.")
    elif kind == "learning":
        lines.append("\nВ дедлайне спрошу результат и предложу записать его в дневник.")
    else:
        lines.append("\nВ дедлайне спрошу, как прошла тренировка.")
    return "\n".join(lines)


def activity_time_label(activity, tz: ZoneInfo) -> str:
    end = activity.deadline_at.astimezone(tz).strftime("%H:%M")
    if activity.start_at is not None:
        start = activity.start_at.astimezone(tz).strftime("%H:%M")
        return f"{start}–{end}"
    return end


def start_reminder_text(activity, tz: ZoneInfo) -> str:
    icon = KIND_ICONS.get(activity.kind, "📌")
    return (
        "⏰ <b>Скоро начало</b>\n\n"
        f"{icon} {esc(activity.title)}\n"
        f"<i>Интервал: {activity_time_label(activity, tz)}.</i>"
    )


def checkin_text(activity, tz: ZoneInfo, *, late: bool = False) -> str:
    local = activity.deadline_at.astimezone(tz)
    icon = KIND_ICONS.get(activity.kind, "📌")
    text = (
        f"⏰ <b>{local.strftime('%H:%M')}</b> — <b>Как результаты?</b>\n\n"
        f"{icon} {esc(activity.title)}"
    )
    if activity.start_at is not None:
        text += f"\n<i>Интервал: {activity_time_label(activity, tz)}.</i>"
    if late:
        text += "\n\n<i>Напоминаю с опозданием: бот был недоступен.</i>"
    return text


def task_list_text(tasks: list, day: date, tz: ZoneInfo) -> str:
    if not tasks:
        return "📅 На сегодня дел нет. /plan — добавить."

    lines = [f"📅 <b>Планы на {format_day(day, include_year=False)}</b>", ""]
    for activity in tasks:
        icon = STATUS_ICONS.get(activity.status, "•")
        lines.append(
            f"{icon} <b>{activity_time_label(activity, tz)}</b> — {esc(activity.title)}"
        )

    active = sum(1 for item in tasks if item.status == "pending")
    done = sum(1 for item in tasks if item.status == "done")
    partial = sum(1 for item in tasks if item.status == "partial")
    failed = sum(1 for item in tasks if item.status == "failed")
    summary = [f"В работе: {active}", f"Сделано: {done}"]
    if partial:
        summary.append(f"Частично: {partial}")
    if failed:
        summary.append(f"Не сделано: {failed}")
    lines.extend(["", " · ".join(summary)])
    return "\n".join(lines)


def active_tasks_text(tasks: list, tz: ZoneInfo) -> str:
    lines = ["На сегодня ещё запланировано:"]
    for activity in tasks[:5]:
        icon = KIND_ICONS.get(activity.kind, "📌")
        lines.append(
            f"• {icon} <b>{activity_time_label(activity, tz)}</b> — "
            f"{esc(activity.title)}"
        )
    if len(tasks) > 5:
        lines.append(f"…и ещё {len(tasks) - 5}.")
    lines.append("\nВернусь в дедлайны.")
    return "\n".join(lines)


def next_task_line(activity, tz: ZoneInfo) -> str:
    icon = KIND_ICONS.get(activity.kind, "📌")
    return (
        f"Следующее: {icon} <b>{activity_time_label(activity, tz)}</b> — "
        f"{esc(activity.title)}."
    )


def more_question_text(retry_title: str | None = None) -> str:
    if retry_title:
        return f"Есть что делать? Продолжить «{esc(retry_title)}»?"
    return "Есть что делать?"


def strength_question_text() -> str:
    return "Есть силы?"


def limits_question_text() -> str:
    return "Есть ограничения (по месту)?"


def learning_prompt_text() -> str:
    return (
        "📚 <b>Обучение</b>\n\n"
        "Что будешь изучать? Пришли так:\n"
        "<b>тема — 18:00</b>\n\n"
        "В это время спрошу, как результаты."
    )


def sport_prompt_text() -> str:
    return (
        "🏃 <b>Спорт</b>\n\n"
        "Что за тренировка? Пришли так:\n"
        "<b>пробежка — 18:00</b>\n\n"
        "В это время спрошу, как результаты."
    )


def no_plans_text() -> str:
    return "Понял: планов на сегодня нет."


def sleep_prompt_text() -> str:
    return (
        "🌙 <b>Спать</b>\n\n"
        "На сколько или до какого времени? Напоминания на время сна приостановлю, "
        "а дедлайны активных дел сдвину.\n\n"
        "Выбери вариант ниже или напиши: <b>30</b>, <b>+45</b>, "
        "<b>16:30</b>, <b>07:00</b>."
    )


def sleep_custom_prompt_text() -> str:
    return (
        "Напиши, сколько спать или до какого времени.\n\n"
        "Примеры: <b>30</b>, <b>+45</b>, <b>1 час</b>, <b>16:30</b>, "
        "<b>07:00</b>.\n"
        "Если время уже прошло, разбужу в это время завтра."
    )


def sleep_started_text(
    wake_local: datetime,
    now_local: datetime,
    active_count: int,
) -> str:
    label = format_when(wake_local, now_local)
    if active_count:
        active_line = f"Активных дел: {active_count}."
    else:
        active_line = "Активных дел сейчас нет."
    return (
        f"🌙 <b>Сплю до {label}.</b>\n\n"
        "Напоминания не потревожат. Дедлайны, проверки и напоминания о начале "
        "активных дел сдвину на время сна.\n"
        f"{active_line}\n\n"
        "Проснусь — напишу. Если встанешь раньше — /wake или кнопка ниже."
    )


def sleep_already_text(wake_local: datetime, now_local: datetime) -> str:
    return (
        f"🌙 Уже сплю до {format_when(wake_local, now_local)}.\n"
        "Проснусь — напишу. Если встанешь раньше — /wake."
    )


def not_sleeping_text() -> str:
    return "Сейчас я не в режиме сна."


def wake_more_text() -> str:
    return "☀️ <b>Проснулся!</b>\n\nЕсть что делать?"


def wake_active_text(tasks: list, tz: ZoneInfo) -> str:
    lines = ["☀️ <b>Проснулся!</b>", "", "Продолжаем. Активные дела:"]
    for activity in tasks[:5]:
        icon = KIND_ICONS.get(activity.kind, "📌")
        lines.append(
            f"• {icon} <b>{activity_time_label(activity, tz)}</b> — "
            f"{esc(activity.title)}"
        )
    if len(tasks) > 5:
        lines.append(f"…и ещё {len(tasks) - 5}.")
    lines.append(
        "\nДедлайны и напоминания сдвинуты на время сна. Вернусь к ним в свой срок."
    )
    return "\n".join(lines)


def journal_menu_text() -> str:
    return (
        "📝 <b>Дневник</b>\n\n"
        "Что записать?\n"
        "📚 Знание — что нового узнал(а).\n"
        "🛠 Умение — узнал(а) и закрепил(а) на практике.\n"
        "🏆 Навык — отработал(а) до должного уровня."
    )


def journal_prompt_text(kind: str) -> str:
    prompts = {
        "knowledge": "Что нового узнал(а)? Напиши одним сообщением.",
        "ability": "Что узнал(а) и закрепил(а) на практике? Напиши одним сообщением.",
        "skill": "Что отработал(а) до должного уровня? Напиши одним сообщением.",
    }
    icon = JOURNAL_ICONS.get(kind, "📝")
    label = JOURNAL_LABELS.get(kind, "Запись")
    return f"{icon} <b>{label}</b>\n\n{prompts.get(kind, 'Напиши запись одним сообщением.')}"


def learning_result_prompt_text() -> str:
    return (
        "✅ <b>Обучение завершено.</b>\n\n"
        "Запиши результат в дневник одним сообщением:\n"
        "<code>Знание: что нового узнал(а)\n"
        "Умение: что узнал(а) и закрепил(а) на практике\n"
        "Навык: что отработал(а) до должного уровня</code>\n\n"
        "Можно заполнить не все строки. Если не хочешь записывать — нажми «Пропустить»."
    )


def journal_saved_text(kind: str, text: str) -> str:
    icon = JOURNAL_ICONS.get(kind, "📝")
    label = JOURNAL_LABELS.get(kind, "Запись").lower()
    return f"{icon} Записал в «{label}»: {esc(short(text))}"


def learning_result_saved_text(entries: list) -> str:
    counts: dict[str, int] = {}
    for entry in entries:
        counts[entry.kind] = counts.get(entry.kind, 0) + 1
    parts = [
        f"{counts[kind]} {JOURNAL_LABELS[kind].lower()}"
        for kind in JOURNAL_KINDS
        if kind in counts
    ]
    return "📝 Записал в дневник: " + ", ".join(parts) + "."
