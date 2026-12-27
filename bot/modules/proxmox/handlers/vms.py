import asyncio
import logging
from aiogram import Router, F
from aiogram.types import CallbackQuery
from modules.proxmox.api import proxmox, proxmox_manager
from modules.proxmox.keyboards import get_vm_control_keyboard
from core.messages.proxmox import (
    build_proxmox_host_status_rich_message,
    build_proxmox_vm_status_rich_message,
    get_proxmox_btn_text,
    get_proxmox_error_text,
    get_proxmox_host_reboot_confirm_text,
    get_proxmox_host_status_text,
    get_proxmox_toast_text,
    get_proxmox_vm_status_text,
)
from core.sender import edit_rich_message, safe_callback_answer, safe_edit_text

router = Router(name="proxmox_vms_router")

_ORIG_GET_VM_CONTROL_KEYBOARD = get_vm_control_keyboard


def _resolve_wl_key(host_id: str, vmid: str, vm_type: str) -> str:
    if vm_type == "host" or str(vmid) == "0":
        return proxmox_manager.storage_host_key(host_id)
    if vm_type == "lxc":
        return proxmox_manager.lxc_node_key(host_id, int(vmid)) if str(vmid).isdigit() else f"lxc_{vmid}"
    return proxmox_manager.vm_node_key(host_id, int(vmid)) if str(vmid).isdigit() else f"vm_{vmid}"


async def _try_edit_rich_status_card(
    callback: CallbackQuery,
    rich_msg: object,
    *,
    answer_callback: bool,
    actual_toast_key: str,
    log_tag: str,
) -> bool:
    """Пытается обновить карточку Rich Variant A; возвращает False при необходимости fallback."""
    if rich_msg is None or callback.message is None:
        return False
    try:
        res = await edit_rich_message(
            chat_id=callback.message.chat.id,
            message_id=callback.message.message_id,
            text=rich_msg,
        )
        if answer_callback:
            if res is not None:
                await safe_callback_answer(callback)
            else:
                await safe_callback_answer(callback, get_proxmox_toast_text(actual_toast_key))
        return True
    except Exception as rich_err:
        logging.warning("%s: %s", log_tag, rich_err)
        return False


async def _render_vm_status(
    callback: CallbackQuery,
    node_ref: str,
    vmid: str,
    vm_type: str,
    answer_callback: bool = True,
) -> None:
    client, real_node = proxmox_manager.parse_node_ref(node_ref)
    api_client = client or proxmox
    host_id = client.host_id if client else "local"
    display_node = f"{api_client.display_name} / {real_node}" if proxmox_manager.has_multiple_hosts() else real_node
    is_host = vm_type == 'host' or str(vmid) == '0'
    wl_key = _resolve_wl_key(host_id, vmid, vm_type)

    if is_host:
        status_data = await asyncio.to_thread(api_client.get_node_status, real_node)
        status_data = status_data or {}

        if get_vm_control_keyboard is _ORIG_GET_VM_CONTROL_KEYBOARD:
            rich_msg = build_proxmox_host_status_rich_message(
                node_ref,
                display_node,
                status_data,
                wl_node_key=wl_key,
                vmid=vmid,
            )
            if await _try_edit_rich_status_card(
                callback,
                rich_msg,
                answer_callback=answer_callback,
                actual_toast_key="host_data_actual",
                log_tag="proxmox_rich_host_status_fallback",
            ):
                return

        text = get_proxmox_host_status_text(display_node, status_data)
        _, modified = await safe_edit_text(
            callback.message,
            text,
            reply_markup=get_vm_control_keyboard(node_ref, vmid, vm_type, is_running=True),
        )
        if answer_callback:
            if modified:
                await safe_callback_answer(callback)
            else:
                await safe_callback_answer(callback, get_proxmox_toast_text("host_data_actual"))
        return

    status_data = await asyncio.to_thread(api_client.get_vm_status, real_node, vmid, is_lxc=(vm_type == 'lxc'))
    status_data = status_data or {}
    is_running = status_data.get('status') == 'running'

    if get_vm_control_keyboard is _ORIG_GET_VM_CONTROL_KEYBOARD:
        rich_msg = build_proxmox_vm_status_rich_message(
            node_ref,
            display_node,
            vmid,
            vm_type,
            status_data,
            wl_key=wl_key,
        )
        if await _try_edit_rich_status_card(
            callback,
            rich_msg,
            answer_callback=answer_callback,
            actual_toast_key="vm_data_actual",
            log_tag="proxmox_rich_vm_status_fallback",
        ):
            return

    text = get_proxmox_vm_status_text(vmid, vm_type, status_data)
    _, modified = await safe_edit_text(
        callback.message,
        text,
        reply_markup=get_vm_control_keyboard(node_ref, vmid, vm_type, is_running),
    )
    if answer_callback:
        if modified:
            await safe_callback_answer(callback)
        else:
            await safe_callback_answer(callback, get_proxmox_toast_text("vm_data_actual"))


@router.callback_query(F.data.startswith("vm_"))
async def process_vm_select(callback: CallbackQuery):
    try:
        # callback.data starts with "vm_"
        data = callback.data[len("vm_"):]
        parts = data.rsplit("_", 2)
        node_name = parts[0]
        vmid = parts[1]
        vm_type = parts[2]
        await _render_vm_status(callback, node_name, vmid, vm_type)
    except Exception as e:
        await safe_callback_answer(callback, get_proxmox_error_text("error_vm_load", e), show_alert=True)

@router.callback_query(F.data.regexp(r"^cmd_(start|stop|shutdown|reboot)_"))
async def process_vm_control(callback: CallbackQuery):
    answered = False
    try:
        # callback.data looks like "cmd_{action}_{node_name}_{vmid}_{vm_type}"
        data = callback.data[len("cmd_"):]
        parts = data.split("_", 1)
        action = parts[0]
        remaining = parts[1]
        
        rem_parts = remaining.rsplit("_", 2)
        node_ref = rem_parts[0]
        vmid = rem_parts[1]
        vm_type = rem_parts[2]

        client, real_node = proxmox_manager.parse_node_ref(node_ref)
        api_client = client or proxmox
        is_lxc = (vm_type == 'lxc')

        if action == "start":
            await asyncio.to_thread(api_client.start_vm, real_node, vmid, is_lxc)
        elif action == "stop":
            await asyncio.to_thread(api_client.stop_vm, real_node, vmid, is_lxc)
        elif action == "shutdown":
            await asyncio.to_thread(api_client.shutdown_vm, real_node, vmid, is_lxc)
        elif action == "reboot":
            await asyncio.to_thread(api_client.reboot_vm, real_node, vmid, is_lxc)

        answered = await safe_callback_answer(callback, get_proxmox_toast_text("exec_cmd", action=action), show_alert=False)

        await asyncio.sleep(2)
        await _render_vm_status(callback, node_ref, vmid, vm_type, answer_callback=False)
        
    except Exception as e:
        err_text = get_proxmox_error_text("error_cmd", e)
        if not answered:
            await safe_callback_answer(callback, err_text, show_alert=True)
        elif getattr(callback, "message", None):
            try:
                await callback.message.answer(err_text)
            except Exception:
                pass

@router.callback_query(F.data.startswith("cmd_reboot_host_confirm_"))
async def process_host_reboot_confirm(callback: CallbackQuery):
    try:
        node_ref = callback.data.removeprefix("cmd_reboot_host_confirm_")
        client, real_node = proxmox_manager.parse_node_ref(node_ref)
        display_node = f"{client.display_name} / {real_node}" if (client and proxmox_manager.has_multiple_hosts()) else real_node
        from aiogram.types import InlineKeyboardMarkup
        from core.rich import build_inline_button
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [build_inline_button(get_proxmox_btn_text("confirm_host_reboot_yes"), callback_data=f"cmd_reboot_host_exec_{node_ref}", style="danger", emoji_key="warn")],
            [build_inline_button(get_proxmox_btn_text("confirm_host_reboot_cancel"), callback_data=f"vm_{node_ref}_0_host", emoji_key="cross")]
        ])
        await safe_edit_text(
            callback.message,
            get_proxmox_host_reboot_confirm_text(display_node),
            reply_markup=kb,
        )
        await safe_callback_answer(callback)
    except Exception as e:
        await safe_callback_answer(callback, get_proxmox_error_text("error", e), show_alert=True)

@router.callback_query(F.data.startswith("cmd_reboot_host_exec_"))
async def process_host_reboot_exec(callback: CallbackQuery):
    try:
        node_ref = callback.data.removeprefix("cmd_reboot_host_exec_")
        client, real_node = proxmox_manager.parse_node_ref(node_ref)
        api_client = client or proxmox
        await asyncio.to_thread(api_client.reboot_node, real_node)
        await safe_callback_answer(callback, get_proxmox_toast_text("host_reboot_initiated", node_name=real_node), show_alert=True)
    except Exception as e:
        await safe_callback_answer(callback, get_proxmox_error_text("error_cmd", e), show_alert=True)
