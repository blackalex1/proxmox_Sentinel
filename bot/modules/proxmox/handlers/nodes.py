from aiogram import Router, types, F
from aiogram.types import CallbackQuery
from modules.proxmox.keyboards import get_node_keyboard_async, get_vms_keyboard_async
from core.messages.keyboards import get_button_text
from core.navigation import build_inline_nav_rows
from core.messages.proxmox import (
    get_proxmox_error_text,
    get_proxmox_nodes_menu_text,
    get_proxmox_vms_menu_text,
)
from core.sender import safe_callback_answer, safe_edit_text

router = Router(name="proxmox_nodes_router")

async def _render_nodes_menu(callback: CallbackQuery, error_key: str) -> None:
    """Отображает главное меню выбора нод Proxmox."""
    try:
        from aiogram.types import InlineKeyboardMarkup
        kb = list((await get_node_keyboard_async()).inline_keyboard)
        kb.extend(build_inline_nav_rows())

        await safe_edit_text(
            callback.message,
            get_proxmox_nodes_menu_text(),
            reply_markup=InlineKeyboardMarkup(inline_keyboard=kb),
        )
        await safe_callback_answer(callback)
    except Exception as e:
        await safe_callback_answer(callback, get_proxmox_error_text(error_key, e), show_alert=True)


@router.callback_query(F.data == "proxmox_main")
async def process_proxmox_main(callback: CallbackQuery):
    await _render_nodes_menu(callback, error_key="error_connect")


@router.callback_query(F.data == "back_to_nodes")
async def process_back_to_nodes(callback: CallbackQuery):
    await _render_nodes_menu(callback, error_key="error")

@router.callback_query(F.data.startswith("node_"))
async def process_node_select(callback: CallbackQuery):
    try:
        node_ref = callback.data.removeprefix("node_")
        from modules.proxmox.api import proxmox_manager
        client, real_node = proxmox_manager.parse_node_ref(node_ref)
        display_node = f"{client.display_name} / {real_node}" if (client and proxmox_manager.has_multiple_hosts()) else real_node
        await safe_edit_text(
            callback.message,
            get_proxmox_vms_menu_text(display_node),
            reply_markup=await get_vms_keyboard_async(node_ref),
        )
        await safe_callback_answer(callback)
    except Exception as e:
        await safe_callback_answer(callback, get_proxmox_error_text("error", e), show_alert=True)
