import logging
import html
from aiogram import Router, types, F
from aiogram.filters.command import Command
from aiogram.types import InlineKeyboardMarkup, CallbackQuery

from core.db import execute_read_all
from core.messages.threats import get_threats_table
from core.messages.keyboards import get_button_text
from core.navigation import build_inline_nav_markup
from core.sender import send_rich_message, edit_rich_message, safe_callback_answer

router = Router(name="core_threats_router")

async def get_threats_text_and_markup() -> tuple[str, InlineKeyboardMarkup]:
    incidents = await execute_read_all("SELECT * FROM ips_incidents ORDER BY id DESC LIMIT 10")
    text = get_threats_table(incidents)
    kb = build_inline_nav_markup(
        refresh_cb="threats_refresh",
        refresh_text=get_button_text("btn_refresh"),
        refresh_style="primary",
    )
    return text, kb

@router.message(Command("threats"))
async def cmd_threats(message: types.Message):
    text, kb = await get_threats_text_and_markup()
    await send_rich_message(message.chat.id, text, reply_markup=kb)

@router.callback_query(F.data == "threats_refresh")
async def cb_threats_refresh(callback: CallbackQuery):
    text, kb = await get_threats_text_and_markup()
    try:
        await edit_rich_message(callback.message.chat.id, callback.message.message_id, text, reply_markup=kb)
    except Exception as e:
        logging.error(f"Error refreshing threats log: {e}")
    finally:
        await safe_callback_answer(callback)

