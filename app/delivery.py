from __future__ import annotations

from aiogram import Bot
from aiogram.types import FSInputFile

from .report import ReportData


async def deliver_report(bot: Bot, chat_id: int, report: ReportData) -> None:
    """Отправить текстовую сводку и Excel-файл."""
    await bot.send_message(chat_id=chat_id, text=report.message)
    await bot.send_document(
        chat_id=chat_id,
        document=FSInputFile(report.file_path),
    )
