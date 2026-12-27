import logging
from aiogram import Router, F
from aiogram.types import CallbackQuery, InlineKeyboardMarkup

from modules.proxmox.keyboards import (
    _build_node_keyboard,
    _build_vms_keyboard,
    collect_node_vms_async,
    collect_proxmox_nodes_async,
    decode_proxmox_vms_cb,
    encode_proxmox_vms_cb,
    get_node_keyboard_async,
    get_vms_keyboard_async,
)
from core.navigation import build_inline_nav_rows
from core.messages.proxmox import (
    build_proxmox_nodes_rich_message,
    build_proxmox_vms_rich_message,
    get_proxmox_error_text,
    get_proxmox_nodes_menu_text,
    get_proxmox_toast_text,
    get_proxmox_vms_menu_text,
)
from core.sender import edit_rich_message, safe_callback_answer, safe_edit_text

router = Router(name="proxmox_nodes_router")

_ORIG_GET_NODE_KEYBOARD_ASYNC = get_node_keyboard_async
_ORIG_GET_VMS_KEYBOARD_ASYNC = get_vms_keyboard_async


async def _render_nodes_menu(
    callback: CallbackQuery,
    error_key: str,
    *,
    page: int = 0,
) -> None:
    """Отображает главное меню выбора серверов Proxmox (Rich Dashboard + fallback)."""
    try:
        if get_node_keyboard_async is not _ORIG_GET_NODE_KEYBOARD_ASYNC:
            kb = list((await get_node_keyboard_async()).inline_keyboard)
            kb.extend(build_inline_nav_rows(refresh_cb="proxmox_main"))
            await safe_edit_text(
                callback.message,
                get_proxmox_nodes_menu_text(),
                reply_markup=InlineKeyboardMarkup(inline_keyboard=kb),
            )
            await safe_callback_answer(callback)
            return

        nodes = await collect_proxmox_nodes_async()
        rich_msg = build_proxmox_nodes_rich_message(nodes, page=page)
        if rich_msg is not None and callback.message is not None:
            try:
                await edit_rich_message(
                    chat_id=callback.message.chat.id,
                    message_id=callback.message.message_id,
                    text=rich_msg,
                )
                await safe_callback_answer(callback)
                return
            except Exception as rich_err:
                logging.warning("proxmox_rich_nodes_fallback: %s", rich_err)

        kb = list(_build_node_keyboard(nodes).inline_keyboard)
        kb.extend(build_inline_nav_rows(refresh_cb="proxmox_main"))
        await safe_edit_text(
            callback.message,
            get_proxmox_nodes_menu_text(),
            reply_markup=InlineKeyboardMarkup(inline_keyboard=kb),
        )
        await safe_callback_answer(callback)
    except Exception as e:
        await safe_callback_answer(callback, get_proxmox_error_text(error_key, e), show_alert=True)


async def _render_node_vms(
    callback: CallbackQuery,
    node_ref: str,
    *,
    tab: str = "all",
    page: int = 0,
) -> None:
    """Отображает выбранный сервер Proxmox и таблицу его ВМ/LXC (Rich Dashboard + fallback)."""
    try:
        if get_vms_keyboard_async is not _ORIG_GET_VMS_KEYBOARD_ASYNC:
            from modules.proxmox.api import proxmox_manager

            client, real_node = proxmox_manager.parse_node_ref(node_ref)
            display_node = (
                f"{client.display_name} / {real_node}"
                if (client and proxmox_manager.has_multiple_hosts())
                else real_node
            )
            await safe_edit_text(
                callback.message,
                get_proxmox_vms_menu_text(display_node),
                reply_markup=await get_vms_keyboard_async(node_ref),
            )
            await safe_callback_answer(callback)
            return

        _client, _real_node, display_node, vms = await collect_node_vms_async(node_ref)
        rich_msg = build_proxmox_vms_rich_message(
            node_ref,
            display_node,
            vms,
            tab=tab,
            page=page,
            make_view_cb=encode_proxmox_vms_cb,
        )
        if rich_msg is not None and callback.message is not None:
            try:
                await edit_rich_message(
                    chat_id=callback.message.chat.id,
                    message_id=callback.message.message_id,
                    text=rich_msg,
                )
                await safe_callback_answer(callback)
                return
            except Exception as rich_err:
                logging.warning("proxmox_rich_vms_fallback: %s", rich_err)

        await safe_edit_text(
            callback.message,
            get_proxmox_vms_menu_text(display_node),
            reply_markup=_build_vms_keyboard(node_ref, vms),
        )
        await safe_callback_answer(callback)
    except Exception as e:
        await safe_callback_answer(callback, get_proxmox_error_text("error", e), show_alert=True)


@router.callback_query(F.data == "proxmox_main")
async def process_proxmox_main(callback: CallbackQuery):
    await _render_nodes_menu(callback, error_key="error_connect")


@router.callback_query(F.data == "back_to_nodes")
async def process_back_to_nodes(callback: CallbackQuery):
    await _render_nodes_menu(callback, error_key="error")


@router.callback_query(F.data.startswith("pnodes:"))
async def process_nodes_page(callback: CallbackQuery):
    try:
        page = max(0, int(callback.data.split(":", 1)[1]))
    except ValueError:
        page = 0
    await _render_nodes_menu(callback, error_key="error", page=page)


@router.callback_query(F.data.startswith("node_"))
async def process_node_select(callback: CallbackQuery):
    node_ref = callback.data.removeprefix("node_")
    await _render_node_vms(callback, node_ref, tab="all", page=0)


@router.callback_query(F.data.startswith("pvms:"))
async def process_node_vms_view(callback: CallbackQuery):
    decoded = decode_proxmox_vms_cb(callback.data)
    if decoded is None:
        await safe_callback_answer(
            callback,
            get_proxmox_toast_text("vms_session_expired_toast"),
            show_alert=True,
        )
        return
    node_ref, tab, page = decoded
    await _render_node_vms(callback, node_ref, tab=tab, page=page)
