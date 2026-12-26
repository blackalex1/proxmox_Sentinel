import logging
from typing import Optional
from aiogram import Router, types, F
from aiogram.filters.command import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery

from core.messages.keyboards import (
    get_clear_outbox_text,
    get_help_text,
    get_id_message_text,
    get_main_menu_text,
    get_reply_button_triggers,
    get_welcome_message_text,
)
from core.navigation import build_inline_nav_markup
from core.sender import edit_rich_message, safe_callback_answer, send_rich_message

from .keyboards import (
    build_help_rich_message,
    build_main_menu_rich_message,
    get_main_menu_keyboard,
    get_persistent_reply_keyboard,
)

router = Router(name="core_base_router")


async def _send_main_menu_panel(chat_id: int) -> None:
    """Отправляет главное меню (Rich Dashboard Варианта 2 с fallback на классическую клавиатуру)."""
    rich_dashboard = build_main_menu_rich_message()
    if rich_dashboard is not None:
        try:
            await send_rich_message(chat_id, rich_dashboard)
            return
        except Exception as e:
            logging.warning("rich_dashboard_send_failed_fallback: %s", e)
    await send_rich_message(
        chat_id,
        get_main_menu_text(),
        reply_markup=get_main_menu_keyboard(),
    )


async def _edit_main_menu_panel(chat_id: int, message_id: int) -> None:
    """Редактирует сообщение в главное меню (Rich Dashboard Варианта 2 с fallback на классику)."""
    rich_dashboard = build_main_menu_rich_message()
    if rich_dashboard is not None:
        try:
            await edit_rich_message(chat_id, message_id, rich_dashboard)
            return
        except Exception as e:
            logging.warning("rich_dashboard_edit_failed_fallback: %s", e)
    await edit_rich_message(
        chat_id,
        message_id,
        get_main_menu_text(),
        reply_markup=get_main_menu_keyboard(),
    )


@router.message(Command("start"))
@router.message(F.text.in_(get_reply_button_triggers("reply_control_panel")))
async def cmd_start(message: types.Message):
    # Активируем обновлённую нижнюю панель при явной команде /start
    if isinstance(message.text, str) and message.text.strip().startswith("/start"):
        try:
            await message.answer(
                get_welcome_message_text(),
                parse_mode="HTML",
                reply_markup=get_persistent_reply_keyboard(styled=True),
            )
        except Exception:
            try:
                await message.answer(
                    get_welcome_message_text(),
                    parse_mode="HTML",
                    reply_markup=get_persistent_reply_keyboard(styled=False),
                )
            except Exception as e:
                logging.debug("welcome_reply_keyboard_skipped: %s", e)

    await _send_main_menu_panel(message.chat.id)


@router.message(F.text.in_(get_reply_button_triggers("reply_system_status")))
async def btn_status(message: types.Message):
    from .status import cmd_status
    await cmd_status(message)


@router.message(F.text.in_(get_reply_button_triggers("reply_help")))
async def btn_help(message: types.Message):
    await cmd_help(message)


@router.callback_query(F.data == "main_menu")
async def process_main_menu(callback: CallbackQuery, state: Optional[FSMContext] = None):
    try:
        if state is not None:
            await state.clear()
        if callback.message:
            await _edit_main_menu_panel(callback.message.chat.id, callback.message.message_id)
    except Exception as e:
        logging.error("error_returning_to_main_menu", e)
    finally:
        await safe_callback_answer(callback)


@router.message(Command("id"))
async def cmd_id(message: types.Message):
    user_id = message.from_user.id
    chat_id = message.chat.id
    await message.answer(
        get_id_message_text(user_id=user_id, chat_id=chat_id),
        parse_mode="HTML"
    )


@router.message(Command("help"))
async def cmd_help(message: types.Message):
    rich_help = build_help_rich_message()
    if rich_help is not None:
        try:
            await send_rich_message(message.chat.id, rich_help)
            return
        except Exception as e:
            logging.debug("rich_help_send_fallback: %s", e)
    await send_rich_message(message.chat.id, get_help_text())


@router.message(Command("clear_outbox"))
async def cmd_clear_outbox(message: types.Message):
    from core.outbox import outbox
    dropped_count = outbox.clear_queue()
    await message.answer(get_clear_outbox_text(dropped_count), parse_mode="HTML")


@router.callback_query(F.data == "help_info")
async def callback_help_info(callback: CallbackQuery):
    try:
        if callback.message:
            rich_help = build_help_rich_message()
            if rich_help is not None:
                try:
                    await edit_rich_message(
                        callback.message.chat.id,
                        callback.message.message_id,
                        rich_help,
                    )
                    return
                except Exception as e:
                    logging.debug("rich_help_edit_fallback: %s", e)
            kb = build_inline_nav_markup(menu_style="primary")
            await edit_rich_message(
                callback.message.chat.id,
                callback.message.message_id,
                get_help_text(),
                reply_markup=kb,
            )
    except Exception as e:
        logging.error("error_showing_help", e)
    finally:
        await safe_callback_answer(callback)


@router.callback_query(F.data == "noop")
async def callback_noop(callback: CallbackQuery):
    await safe_callback_answer(callback)
