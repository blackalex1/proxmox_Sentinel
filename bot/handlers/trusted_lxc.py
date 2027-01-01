import asyncio
import logging
from typing import Optional
from aiogram import F, Router, types
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardMarkup

from core.db import add_trusted_vpn_vmid, remove_trusted_vpn_vmid
from core.rich import build_inline_button
from core.messages.keyboards import get_button_text
from core.messages.whitelist import (
    get_trusted_lxc_menu_text,
    get_whitelist_text,
    is_trusted_lxc_menu_text,
)
from core.navigation import build_inline_nav_markup, build_inline_nav_rows
from core.outbox import outbox
from core.sender import safe_callback_answer, safe_edit_text
from core.spectre_client import spectre_manager
from modules.proxmox.api import proxmox_manager
import modules.proxmox.monitor.firewall as proxmox_firewall
from modules.proxmox.monitor.state import lxc_name_cache
from modules.proxmox.monitor.trusted_vmids import (
    canonical_host_id,
    get_system_trusted_panel_refs_sync,
    get_trusted_vpn_refs_sync,
    is_system_trusted_panel,
    local_host_aliases,
    update_trusted_vpn_vmids_cache,
)

router = Router(name="core_trusted_lxc_router")


def _format_host_tag(host_id: Optional[str]) -> str:
    """Возвращает префикс хоста вида '[PVE-Main] ' для мультихоста или удалённого PVE."""
    hid = host_id or "local"
    if not (proxmox_manager.has_multiple_hosts() or not proxmox_manager.is_local_host(hid)):
        return ""
    client = proxmox_manager.get_client(hid)
    label = client.display_name if client else hid
    return f"[{label}] "


class TrustedLxcState(StatesGroup):
    waiting_for_trusted_vmid = State()


@router.callback_query(F.data == "wl_trusted_vmids")
async def cb_whitelist_trusted_vmids(
    callback: CallbackQuery,
    state: Optional[FSMContext] = None,
    answer_callback: bool = True,
):
    if state:
        await state.clear()
    trusted_refs = get_trusted_vpn_refs_sync()
    system_panel_refs = get_system_trusted_panel_refs_sync()

    trusted_items = []
    kb_buttons = [
        [build_inline_button(get_whitelist_text("btn_add_trusted"), callback_data="wl_add_trusted", style="success")]
    ]
    for hid, v in trusted_refs:
        c_name = proxmox_manager.resolve_lxc_display_name(
            hid,
            v,
            prefer_spectre=True,
            name_cache=lxc_name_cache,
        )
        host_tag = _format_host_tag(hid)
        is_system_panel = (hid, v) in system_panel_refs
        trusted_items.append((host_tag, v, c_name, is_system_panel))

        if not is_system_panel:
            name = f" ({c_name})" if c_name else ""
            cb_ref = proxmox_manager.trusted_cb_ref(hid, v)
            kb_buttons.append([
                build_inline_button(
                    get_whitelist_text("btn_remove_trusted", host_tag=host_tag, vmid=v, name=name),
                    callback_data=f"untrust_lxc:{cb_ref}",
                    emoji_key="trash",
                    style="danger",
                )
            ])

    text = get_trusted_lxc_menu_text(trusted_items)
    kb_buttons.extend(
        build_inline_nav_rows(
            back_cb="whitelist_main",
            back_text=get_whitelist_text("btn_back_short"),
        )
    )

    kb = InlineKeyboardMarkup(inline_keyboard=kb_buttons)
    try:
        await safe_edit_text(callback.message, text, reply_markup=kb, text_as_kwarg=True)
    except Exception:
        pass
    if answer_callback:
        await safe_callback_answer(callback)


@router.callback_query(F.data == "wl_add_trusted")
async def cb_add_trusted_vmid_select(callback: CallbackQuery, state: Optional[FSMContext] = None):
    if state:
        await state.clear()
    trusted_set = set(get_trusted_vpn_refs_sync())

    clients = proxmox_manager.iter_clients()
    multi = len(clients) > 1
    lxc_list = []
    for client in clients:
        if not client.proxmox:
            continue
        try:
            resources = await asyncio.to_thread(client.get_all_lxcs)
            for res in (resources or []):
                lxc_list.append((
                    client.host_id,
                    client.display_name,
                    int(res.get('vmid')),
                    res.get('name', 'LXC'),
                    res.get('status', 'unknown'),
                ))
        except Exception as e:
            logging.error(f"Error fetching LXC resources for trusted list ({client.host_id}): {e}")

    kb_buttons = []
    lxc_list.sort(key=lambda x: (x[0], x[2]))
    for hid, h_label, vmid, name, status in lxc_list:
        if (canonical_host_id(hid), vmid) not in trusted_set:
            emoji = "🟢" if status == "running" else "⚪️"
            prefix = f"[{h_label}] " if multi else ""
            cb_ref = proxmox_manager.trusted_cb_ref(hid, vmid)
            kb_buttons.append([
                build_inline_button(
                    f"{emoji} {prefix}LXC {vmid} ({name})",
                    callback_data=f"trust_lxc_menu:{cb_ref}",
                    style="success",
                )
            ])

    kb_buttons.append([
        build_inline_button(get_whitelist_text("btn_enter_vmid_manual"), callback_data="add_trusted_vmid_manual", style="primary")
    ])
    kb_buttons.extend(
        build_inline_nav_rows(
            back_cb="wl_trusted_vmids",
            back_text=get_whitelist_text("btn_back_short"),
        )
    )

    text = get_whitelist_text("trusted_add_title")
    try:
        await safe_edit_text(
            callback.message,
            text,
            reply_markup=InlineKeyboardMarkup(inline_keyboard=kb_buttons),
            text_as_kwarg=True,
        )
    except Exception:
        pass
    await safe_callback_answer(callback)


async def _trust_lxc_container(vmid: int, host_id: Optional[str] = None) -> bool:
    """Добавляет LXC-контейнер в доверенные, обновляет кэш/правила iptables и сбрасывает спам из outbox."""
    canon_hid = canonical_host_id(host_id)
    ok = await add_trusted_vpn_vmid(
        vmid,
        host_id=canon_hid,
        host_aliases=local_host_aliases(host_id),
    )
    if not ok:
        return False
    await update_trusted_vpn_vmids_cache()
    try:
        await proxmox_firewall.ensure_vpn_container_rules_async(host_id=canon_hid, target_vmid=vmid, remove=False)
    except Exception:
        pass
    try:
        outbox.drop_alerts_for_vmid(vmid, host_id=host_id or canon_hid)
    except Exception:
        pass
    return True


@router.callback_query(F.data.startswith("trust_lxc_menu:"))
async def cb_trust_lxc_menu(callback: CallbackQuery):
    try:
        raw_ref = callback.data.split(":", 1)[1]
        host_id, vmid = proxmox_manager.parse_trusted_ref(raw_ref)
        if not await _trust_lxc_container(vmid, host_id=host_id):
            await safe_callback_answer(callback, get_whitelist_text("trusted_add_error"), show_alert=True)
            return

        tag = _format_host_tag(host_id)
        await safe_callback_answer(callback, get_whitelist_text("trusted_added_menu_alert", tag=tag, vmid=vmid), show_alert=True)
        await cb_whitelist_trusted_vmids(callback, None, answer_callback=False)
    except Exception as e:
        logging.error("error_trusting_lxc_menu", e)
        await safe_callback_answer(callback, get_whitelist_text("trusted_add_error"), show_alert=True)


@router.callback_query(F.data == "add_trusted_vmid_manual")
async def cb_add_trusted_vmid_manual(callback: CallbackQuery, state: FSMContext):
    await state.set_state(TrustedLxcState.waiting_for_trusted_vmid)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [build_inline_button(get_whitelist_text("btn_cancel_short"), callback_data="wl_trusted_vmids")]
    ])
    try:
        await safe_edit_text(
            callback.message,
            get_whitelist_text("trusted_enter_vmid_prompt"),
            reply_markup=kb,
        )
    except Exception:
        pass
    await safe_callback_answer(callback)


@router.message(TrustedLxcState.waiting_for_trusted_vmid)
async def process_trusted_vmid_input(message: types.Message, state: FSMContext):
    vmid_text = message.text.strip()
    try:
        host_id, vmid = proxmox_manager.parse_trusted_ref(vmid_text)
    except Exception:
        await message.answer(get_whitelist_text("trusted_invalid_vmid_format"), parse_mode="HTML")
        return
    if not await _trust_lxc_container(vmid, host_id=host_id):
        await message.answer(get_whitelist_text("trusted_add_error"), parse_mode="HTML")
        return

    await state.clear()
    kb = build_inline_nav_markup(
        back_cb="wl_trusted_vmids",
        back_text=get_whitelist_text("btn_to_trusted_containers"),
    )
    tag = _format_host_tag(host_id)
    await message.answer(
        get_whitelist_text("trusted_added_manual_msg", tag=tag, vmid=vmid),
        parse_mode="HTML",
        reply_markup=kb,
    )


@router.callback_query(F.data.startswith("trust_lxc:"))
async def cb_trust_lxc(callback: CallbackQuery):
    try:
        raw_ref = callback.data.split(":", 1)[1]
        host_id, vmid = proxmox_manager.parse_trusted_ref(raw_ref)
        if not await _trust_lxc_container(vmid, host_id=host_id):
            await safe_callback_answer(callback, get_whitelist_text("trusted_add_alert_error"), show_alert=True)
            return

        tag = _format_host_tag(host_id)
        await safe_callback_answer(
            callback,
            get_whitelist_text("trusted_added_alert", tag=tag, vmid=vmid),
            show_alert=True,
        )
        orig_text = callback.message.html_text or callback.message.text or ""
        new_text = f"{orig_text}{get_whitelist_text('trusted_added_footer', tag=tag, vmid=vmid)}"
        try:
            await safe_edit_text(callback.message, new_text, reply_markup=None, text_as_kwarg=True)
        except Exception:
            pass
    except Exception as e:
        logging.error("error_trusting_lxc", e)
        await safe_callback_answer(callback, get_whitelist_text("trusted_add_alert_error"), show_alert=True)


@router.callback_query(F.data.startswith("untrust_lxc:"))
async def cb_untrust_lxc(callback: CallbackQuery):
    try:
        raw_ref = callback.data.split(":", 1)[1]
        host_id, vmid = proxmox_manager.parse_trusted_ref(raw_ref)
        canon_hid = canonical_host_id(host_id)
        tag = _format_host_tag(host_id)
        msg_txt = (callback.message.text or "") if callback.message else ""
        is_trusted_menu = is_trusted_lxc_menu_text(msg_txt)

        if is_system_trusted_panel(vmid, host_id=canon_hid):
            await safe_callback_answer(
                callback,
                get_whitelist_text("trusted_panel_remove_blocked", tag=tag, vmid=vmid),
                show_alert=True,
            )
            if is_trusted_menu:
                await cb_whitelist_trusted_vmids(callback, None, answer_callback=False)
            return

        removed = await remove_trusted_vpn_vmid(
            vmid,
            host_id=canon_hid,
            host_aliases=local_host_aliases(host_id),
        )
        if not removed:
            await safe_callback_answer(callback, get_whitelist_text("trusted_remove_error"), show_alert=True)
            return

        await update_trusted_vpn_vmids_cache()
        try:
            await proxmox_firewall.ensure_vpn_container_rules_async(host_id=canon_hid, target_vmid=vmid, remove=True)
        except Exception:
            pass

        await safe_callback_answer(
            callback,
            get_whitelist_text("trusted_removed_alert", tag=tag, vmid=vmid),
            show_alert=True,
        )
        if is_trusted_menu:
            await cb_whitelist_trusted_vmids(callback, None, answer_callback=False)
        else:
            orig_text = callback.message.html_text or callback.message.text or ""
            new_text = f"{orig_text}{get_whitelist_text('trusted_removed_footer', tag=tag, vmid=vmid)}"
            try:
                await safe_edit_text(callback.message, new_text, reply_markup=None, text_as_kwarg=True)
            except Exception:
                pass
    except Exception as e:
        logging.error("error_untrusting_lxc", e)
        await safe_callback_answer(callback, get_whitelist_text("trusted_remove_error"), show_alert=True)


@router.callback_query(F.data.startswith("qblock:"))
async def cb_quick_block_ip(callback: CallbackQuery):
    try:
        raw = callback.data.removeprefix("qblock:")
        host_id = None
        if raw.startswith("ip:"):
            ip = raw.removeprefix("ip:")
        elif raw.startswith("pve@") and ":" in raw:
            server_key, ip = raw.split(":", 1)
            host_id = server_key[4:]
        else:
            await safe_callback_answer(callback, get_whitelist_text("qblock_invalid_format"), show_alert=True)
            return

        from modules.proxmox.monitor.traffic.firewall import block_local_ip
        reason = get_whitelist_text("qblock_reason")
        if host_id is not None:
            await block_local_ip(ip, delay=3600, reason=reason, host_id=host_id)
        else:
            await block_local_ip(ip, delay=3600, reason=reason)
        host_suffix = f" ({host_id})" if host_id else ""
        await safe_callback_answer(callback, get_whitelist_text("qblock_success_alert", ip=ip, host_suffix=host_suffix), show_alert=True)

        orig_text = callback.message.html_text or callback.message.text or ""
        new_text = f"{orig_text}{get_whitelist_text('qblock_success_footer', ip=ip, host_suffix=host_suffix)}"
        try:
            await safe_edit_text(callback.message, new_text, reply_markup=None, text_as_kwarg=True)
        except Exception:
            pass
    except Exception as e:
        logging.error("error_quick_blocking_ip", e)
        await safe_callback_answer(callback, get_whitelist_text("qblock_error"), show_alert=True)


@router.callback_query(F.data.startswith("copy:ip:"))
async def cb_copy_ip(callback: CallbackQuery):
    try:
        ip = callback.data.removeprefix("copy:ip:")
        await safe_callback_answer(callback, f"{ip}", show_alert=True)
    except Exception:
        await safe_callback_answer(callback)
