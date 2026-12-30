from __future__ import annotations

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup


def _button(text: str, callback_data: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=callback_data)


def checkin_keyboard(activity_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                _button("✅ Сделано", f"a:done:{activity_id}"),
                _button("🟡 Частично", f"a:part:{activity_id}"),
                _button("❌ Не сделано", f"a:fail:{activity_id}"),
            ],
            [
                _button("⏰ +30 минут", f"a:snooze:{activity_id}"),
                _button("📅 Другое время", f"a:resched:{activity_id}"),
            ],
        ]
    )


def morning_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[_button("⏭ Без планов", "plan:none")]]
    )


def sleep_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                _button("30 минут", "slp:30"),
                _button("1 час", "slp:60"),
                _button("2 часа", "slp:120"),
            ],
            [_button("⏰ Другое время", "slp:custom")],
        ]
    )


def wake_now_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[_button("⏰ Встать сейчас", "slp:wake")]]
    )


def more_keyboard(activity_id: int, *, retry: bool) -> InlineKeyboardMarkup:
    yes_label = "✅ Да, продолжу" if retry else "✅ Да, есть"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                _button(yes_label, f"more:yes:{activity_id}"),
                _button("❌ Нет", f"more:no:{activity_id}"),
            ]
        ]
    )


def strength_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[_button("✅ Да", "st:yes"), _button("❌ Нет", "st:no")]]
    )


def limits_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[_button("✅ Да", "lim:yes"), _button("❌ Нет", "lim:no")]]
    )


def journal_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [_button("📚 Знание", "j:knowledge")],
            [_button("🛠 Умение", "j:ability")],
            [_button("🏆 Навык", "j:skill")],
        ]
    )


def skip_learning_result_keyboard(activity_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[_button("⏭ Пропустить", f"jr:skip:{activity_id}")]]
    )
