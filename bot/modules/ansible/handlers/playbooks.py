import asyncio
import os
import glob
import html
import logging
from typing import Optional
from aiogram import Router, types, F
from aiogram.types import CallbackQuery
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

from core.config import settings
from core.runtime_state import get_ansible_reboot_session
from core.sender import edit_rich_message, safe_callback_answer, safe_edit_text, send_rich_message
from core.task_registry import spawn_background_task
from modules.ansible.keyboards import (
    build_ansible_host_select_rich_message,
    build_ansible_main_rich_message,
    build_ansible_reboot_rich_message,
    collect_ansible_playbooks,
    get_ansible_dynamic_host_keyboard,
    get_ansible_main_keyboard,
    get_ansible_reboot_keyboard,
    get_ansible_select_all_targets,
    load_ansible_host_inventory,
    resolve_ansible_playbook_file,
    resolve_ansible_toggle_target,
)
from modules.ansible.inventory import generate_ansible_hosts_ini
from modules.ansible.executor import execute_ansible_playbook, run_reboot_hosts_for_session
from core.messages.ansible import (
    get_ansible_missing_dir_text,
    get_ansible_playbooks_menu_text,
    get_ansible_ask_host_text,
    get_ansible_text,
)


router = Router(name="ansible_router")

_ORIG_GET_ANSIBLE_MAIN_KEYBOARD = get_ansible_main_keyboard


class AnsibleState(StatesGroup):
    waiting_for_host = State()
    waiting_for_reboot = State()


async def _try_deliver_rich_message(
    message: Optional[types.Message],
    rich_msg: Optional[object],
    *,
    log_label: str,
) -> tuple[bool, bool]:
    """Пытается отправить или обновить Rich-сообщение с учётом медиа/документов.

    Возвращает (delivered, not_modified).
    """
    if message is None or rich_msg is None:
        return False, False

    has_non_text_media = bool(
        getattr(message, "document", None)
        or getattr(message, "photo", None)
        or getattr(message, "video", None)
    )
    try:
        if has_non_text_media:
            try:
                await message.delete()
            except Exception:
                pass
            await send_rich_message(message.chat.id, rich_msg)
            return True, False

        try:
            await edit_rich_message(message.chat.id, message.message_id, rich_msg)
        except Exception as edit_err:
            if "there is no text in the message to edit" in str(edit_err).lower():
                try:
                    await message.delete()
                except Exception:
                    pass
                await send_rich_message(message.chat.id, rich_msg)
            else:
                raise
        return True, False
    except Exception as rich_err:
        if "message is not modified" in str(rich_err).lower():
            return True, True
        logging.warning("%s failed, falling back to inline markup: %s", log_label, rich_err)
        return False, False


async def _render_ansible_main(message: Optional[types.Message], *, page: int = 0) -> None:
    """Отрисовывает главное меню Ansible Playbooks (Rich Dashboard с таблицей + fallback)."""
    if message is None:
        return

    playbooks_dir = settings.get_ansible_playbooks_dir()
    await asyncio.to_thread(generate_ansible_hosts_ini, playbooks_dir)
    dir_exists = bool(playbooks_dir and os.path.exists(playbooks_dir))

    if get_ansible_main_keyboard is _ORIG_GET_ANSIBLE_MAIN_KEYBOARD:
        playbooks = await asyncio.to_thread(collect_ansible_playbooks, playbooks_dir) if dir_exists else []
        if dir_exists:
            inventory, _ = await asyncio.to_thread(load_ansible_host_inventory, False, playbooks_dir)
        else:
            inventory = {"groups": {}, "hosts": []}
        rich_msg = build_ansible_main_rich_message(
            playbooks,
            dir_exists=dir_exists,
            playbooks_dir=playbooks_dir or "",
            hosts_count=len(inventory.get("hosts") or []),
            groups_count=len(inventory.get("groups") or {}),
            page=page,
        )
        delivered, _not_modified = await _try_deliver_rich_message(
            message,
            rich_msg,
            log_label="Rich ansible main dashboard",
        )
        if delivered:
            return

    fallback_text = get_ansible_playbooks_menu_text() if dir_exists else get_ansible_missing_dir_text(playbooks_dir or "")
    await safe_edit_text(
        message,
        fallback_text,
        reply_markup=get_ansible_main_keyboard(),
        recreate_on_no_text=True,
    )


@router.callback_query(F.data == "ansible_main")
async def process_ansible_main(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await _render_ansible_main(callback.message, page=0)
    await safe_callback_answer(callback)


@router.callback_query(F.data.startswith("ansible_pb_page:"))
async def process_ansible_pb_page(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    raw_page = callback.data.removeprefix("ansible_pb_page:")
    try:
        page = max(0, int(raw_page))
    except ValueError:
        page = 0
    await _render_ansible_main(callback.message, page=page)
    await safe_callback_answer(callback)

async def _render_host_selection(
    message: Optional[types.Message],
    state: FSMContext,
    *,
    filename: str,
    selected_hosts: list[str],
    page: int = 0,
    inventory: Optional[dict] = None,
    host_to_ip: Optional[dict[str, str]] = None,
) -> None:
    """Отрисовывает экран выбора серверов/групп для плейбука (Rich UI с фолбэком на inline-кнопки)."""
    if not message:
        return

    if inventory is None or host_to_ip is None:
        loaded_inv, loaded_ips = await asyncio.to_thread(load_ansible_host_inventory, False)
        if inventory is None:
            inventory = loaded_inv
        if host_to_ip is None:
            host_to_ip = loaded_ips

    data = await state.get_data()
    use_rich = data.get("use_rich_host_selector")

    if use_rich is not False:
        rich_msg = build_ansible_host_select_rich_message(
            filename,
            selected_hosts,
            refresh_inventory=False,
            page=page,
            inventory=inventory,
            host_to_ip=host_to_ip,
        )
        delivered, not_modified = await _try_deliver_rich_message(
            message,
            rich_msg,
            log_label="Rich host selector",
        )
        if delivered:
            if not not_modified and use_rich is not True:
                await state.update_data(use_rich_host_selector=True)
            return
        if rich_msg is not None:
            await state.update_data(use_rich_host_selector=False)

    ask_msg = get_ansible_ask_host_text(filename, selected_hosts=selected_hosts)
    host_kb = get_ansible_dynamic_host_keyboard(
        selected_hosts,
        refresh_inventory=False,
        page=page,
        inventory=inventory,
    )
    await safe_edit_text(
        message,
        ask_msg,
        reply_markup=host_kb,
        recreate_on_no_text=True,
    )


@router.callback_query(F.data.startswith("ansible_run_"), F.data != "ansible_run_selected")
async def ask_for_host(callback: CallbackQuery, state: FSMContext):
    clean_name = callback.data.removeprefix("ansible_run_")
    playbooks_dir = settings.get_ansible_playbooks_dir()

    files = glob.glob(os.path.join(playbooks_dir, "*.yml")) + glob.glob(os.path.join(playbooks_dir, "*.yaml"))
    playbook_path = resolve_ansible_playbook_file(clean_name, files)

    if not playbook_path or not os.path.exists(playbook_path):
        await safe_callback_answer(callback, get_ansible_text("playbook_not_found"), show_alert=True)
        return

    real_filename = os.path.basename(playbook_path)

    await state.update_data(
        playbook_path=playbook_path,
        real_filename=real_filename,
        selected_hosts=[],
        host_page=0,
        use_rich_host_selector=None,
    )
    await state.set_state(AnsibleState.waiting_for_host)

    inventory, host_to_ip = await asyncio.to_thread(load_ansible_host_inventory, True, playbooks_dir)
    await _render_host_selection(
        callback.message,
        state,
        filename=real_filename,
        selected_hosts=[],
        page=0,
        inventory=inventory,
        host_to_ip=host_to_ip,
    )
    await safe_callback_answer(callback)


@router.callback_query(AnsibleState.waiting_for_host, F.data == "ansible_do_all")
async def process_ansible_all(callback: CallbackQuery, state: FSMContext):
    await execute_ansible_playbook(callback, state, limit_host=None)


@router.callback_query(AnsibleState.waiting_for_host, F.data.startswith("ansible_toggle_h:"))
async def process_ansible_toggle_host(callback: CallbackQuery, state: FSMContext):
    token = callback.data.removeprefix("ansible_toggle_h:")
    data = await state.get_data()
    selected_hosts = list(data.get("selected_hosts", []))
    page = int(data.get("host_page", 0) or 0)
    filename = data.get("real_filename", "")

    inventory, host_to_ip = await asyncio.to_thread(load_ansible_host_inventory, False)
    target = resolve_ansible_toggle_target(token, inventory)

    if target in selected_hosts:
        selected_hosts.remove(target)
    else:
        selected_hosts.append(target)

    await state.update_data(selected_hosts=selected_hosts)
    try:
        await _render_host_selection(
            callback.message,
            state,
            filename=filename,
            selected_hosts=selected_hosts,
            page=page,
            inventory=inventory,
            host_to_ip=host_to_ip,
        )
    except Exception as e:
        logging.error(f"Error updating host selection keyboard: {e}")
    finally:
        await safe_callback_answer(callback)


@router.callback_query(AnsibleState.waiting_for_host, F.data == "ansible_select_all")
async def process_ansible_select_all(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    page = int(data.get("host_page", 0) or 0)
    filename = data.get("real_filename", "")

    inventory, host_to_ip = await asyncio.to_thread(load_ansible_host_inventory, False)
    selected_hosts = get_ansible_select_all_targets(inventory)
    await state.update_data(selected_hosts=selected_hosts)

    await _render_host_selection(
        callback.message,
        state,
        filename=filename,
        selected_hosts=selected_hosts,
        page=page,
        inventory=inventory,
        host_to_ip=host_to_ip,
    )
    await safe_callback_answer(callback, get_ansible_text("toast_all_selected", count=len(selected_hosts)))


@router.callback_query(AnsibleState.waiting_for_host, F.data == "ansible_clear_sel")
async def process_ansible_clear_sel(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    page = int(data.get("host_page", 0) or 0)
    filename = data.get("real_filename", "")

    await state.update_data(selected_hosts=[])
    await _render_host_selection(
        callback.message,
        state,
        filename=filename,
        selected_hosts=[],
        page=page,
    )
    await safe_callback_answer(callback, get_ansible_text("toast_selection_cleared"))


@router.callback_query(AnsibleState.waiting_for_host, F.data.startswith("ansible_host_page:"))
async def process_ansible_host_page(callback: CallbackQuery, state: FSMContext):
    raw_page = callback.data.removeprefix("ansible_host_page:")
    try:
        page = max(0, int(raw_page))
    except ValueError:
        page = 0

    data = await state.get_data()
    selected_hosts = list(data.get("selected_hosts", []))
    filename = data.get("real_filename", "")
    await state.update_data(host_page=page)

    await _render_host_selection(
        callback.message,
        state,
        filename=filename,
        selected_hosts=selected_hosts,
        page=page,
    )
    await safe_callback_answer(callback)


@router.callback_query(AnsibleState.waiting_for_host, F.data == "ansible_refresh_hosts")
async def process_ansible_refresh_hosts(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    selected_hosts = list(data.get("selected_hosts", []))
    page = int(data.get("host_page", 0) or 0)
    filename = data.get("real_filename", "")
    playbooks_dir = settings.get_ansible_playbooks_dir()

    inventory, host_to_ip = await asyncio.to_thread(load_ansible_host_inventory, True, playbooks_dir)
    valid_targets = set(inventory.get("hosts") or []) | set((inventory.get("groups") or {}).keys())
    selected_hosts = [h for h in selected_hosts if h in valid_targets]
    await state.update_data(selected_hosts=selected_hosts)

    await _render_host_selection(
        callback.message,
        state,
        filename=filename,
        selected_hosts=selected_hosts,
        page=page,
        inventory=inventory,
        host_to_ip=host_to_ip,
    )
    await safe_callback_answer(callback, get_ansible_text("toast_targets_refreshed"))


@router.callback_query(AnsibleState.waiting_for_host, F.data == "ansible_run_selected")
async def process_ansible_run_selected(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    selected_hosts = data.get("selected_hosts", [])
    if not selected_hosts:
        await safe_callback_answer(callback, get_ansible_text("no_hosts_selected"), show_alert=True)
        return

    limit_host = ",".join(selected_hosts)
    await execute_ansible_playbook(callback, state, limit_host=limit_host)

@router.message(AnsibleState.waiting_for_host)
async def process_ansible_host_input(message: types.Message, state: FSMContext):
    limit_host = message.text.strip()
    await execute_ansible_playbook(message, state, limit_host=limit_host)

async def _handle_rich_reboot_action(callback: CallbackQuery, targets_selector) -> None:
    """Общий обработчик запуска перезагрузки из Rich-таблицы (одиночный, безопасный или массовый)."""
    if not callback.message:
        await safe_callback_answer(callback, get_ansible_text("toast_reboot_session_expired"), show_alert=True)
        return

    chat_id = callback.message.chat.id
    message_id = callback.message.message_id
    session = get_ansible_reboot_session(chat_id, message_id)
    if not session:
        await safe_callback_answer(callback, get_ansible_text("toast_reboot_session_expired"), show_alert=True)
        return

    async with session["lock"]:
        targets, toast_text, is_alert = targets_selector(session)
        if not targets:
            await safe_callback_answer(callback, toast_text, show_alert=is_alert)
            return

        for host in targets:
            session["statuses"][host] = "rebooting"

        rich_msg = build_ansible_reboot_rich_message(
            filename=session["filename"],
            target_text=session["target_text"],
            returncode=session["returncode"],
            full_log=session["full_log"],
            reboot_hosts=session["hosts"],
            host_statuses=session["statuses"],
            critical_hosts=session["critical_hosts"],
            doc_media=session.get("doc_file_id"),
            log_char_count=session.get("log_char_count"),
        )

    if rich_msg is not None:
        try:
            await edit_rich_message(chat_id, message_id, rich_msg)
        except Exception as e:
            logging.error(f"Error updating rich reboot table before execution: {e}")

    await safe_callback_answer(callback, toast_text, show_alert=is_alert)
    spawn_background_task(
        run_reboot_hosts_for_session(chat_id, message_id, targets),
        name=f"ansible_reboot_{chat_id}_{message_id}",
    )


@router.callback_query(F.data.startswith("ansible_rb:"))
async def process_ansible_rich_reboot_single(callback: CallbackQuery):
    raw_idx = callback.data.removeprefix("ansible_rb:")
    try:
        idx = int(raw_idx)
    except ValueError:
        await safe_callback_answer(callback, get_ansible_text("toast_reboot_session_expired"), show_alert=True)
        return

    def _select(session: dict) -> tuple[list[str], str, bool]:
        hosts = session["hosts"]
        if idx < 0 or idx >= len(hosts):
            return [], get_ansible_text("toast_reboot_session_expired"), True
        host = hosts[idx]
        if session["statuses"].get(host) in ("rebooting", "done"):
            return [], get_ansible_text("toast_already_rebooted", host=host), False
        is_crit = host in session["critical_hosts"]
        toast_key = "toast_rebooting_critical" if is_crit else "toast_rebooting_host"
        return [host], get_ansible_text(toast_key, host=host), False

    await _handle_rich_reboot_action(callback, _select)


@router.callback_query(F.data == "ansible_rb_safe")
async def process_ansible_rich_reboot_safe(callback: CallbackQuery):
    def _select(session: dict) -> tuple[list[str], str, bool]:
        targets = [
            h for h in session["hosts"]
            if session["statuses"].get(h, "pending") in ("pending", "failed")
            and h not in session["critical_hosts"]
        ]
        if not targets:
            return [], get_ansible_text("toast_no_safe_hosts"), False
        return targets, get_ansible_text("toast_rebooting_safe", count=len(targets)), False

    await _handle_rich_reboot_action(callback, _select)


@router.callback_query(F.data == "ansible_rb_all")
async def process_ansible_rich_reboot_all(callback: CallbackQuery):
    def _select(session: dict) -> tuple[list[str], str, bool]:
        targets = [
            h for h in session["hosts"]
            if session["statuses"].get(h, "pending") in ("pending", "failed")
        ]
        if not targets:
            return [], get_ansible_text("toast_no_pending_hosts"), False
        return targets, get_ansible_text("toast_rebooting_all", count=len(targets)), False

    await _handle_rich_reboot_action(callback, _select)


async def _refresh_fallback_reboot_markup(callback: CallbackQuery, state: FSMContext, selected: list[str]) -> None:
    data = await state.get_data()
    reboot_hosts = data.get("reboot_hosts", [])
    critical_hosts = data.get("critical_hosts", [])
    await state.update_data(selected_reboot_hosts=selected)
    try:
        await callback.message.edit_reply_markup(
            reply_markup=get_ansible_reboot_keyboard(reboot_hosts, selected, critical_hosts=critical_hosts)
        )
    except Exception as e:
        logging.error(f"Error updating reboot selection keyboard: {e}")
    finally:
        await safe_callback_answer(callback)


@router.callback_query(AnsibleState.waiting_for_reboot, F.data.startswith("ansible_toggle_reboot:"))
async def process_ansible_toggle_reboot(callback: CallbackQuery, state: FSMContext):
    target = callback.data.removeprefix("ansible_toggle_reboot:")
    data = await state.get_data()
    selected_reboot_hosts = list(data.get("selected_reboot_hosts", []))

    if target in selected_reboot_hosts:
        selected_reboot_hosts.remove(target)
    else:
        selected_reboot_hosts.append(target)

    await _refresh_fallback_reboot_markup(callback, state, selected_reboot_hosts)


@router.callback_query(AnsibleState.waiting_for_reboot, F.data == "ansible_reboot_safe")
async def process_ansible_reboot_safe_select(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    reboot_hosts = data.get("reboot_hosts", [])
    critical_set = set(data.get("critical_hosts", []))
    selected = [h for h in reboot_hosts if h not in critical_set]
    await _refresh_fallback_reboot_markup(callback, state, selected)


@router.callback_query(AnsibleState.waiting_for_reboot, F.data == "ansible_reboot_all")
async def process_ansible_reboot_all_select(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    selected = list(data.get("reboot_hosts", []))
    await _refresh_fallback_reboot_markup(callback, state, selected)


@router.callback_query(AnsibleState.waiting_for_reboot, F.data == "ansible_reboot_none")
async def process_ansible_reboot_none_select(callback: CallbackQuery, state: FSMContext):
    await _refresh_fallback_reboot_markup(callback, state, [])


@router.callback_query(AnsibleState.waiting_for_reboot, F.data == "ansible_reboot_selected")
async def process_ansible_reboot_selected(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    reboot_hosts = list(data.get("reboot_hosts", []))
    selected_reboot_hosts = list(data.get("selected_reboot_hosts", []))
    critical_hosts = list(data.get("critical_hosts", []))
    if not selected_reboot_hosts:
        await safe_callback_answer(callback, get_ansible_text("no_reboot_hosts_selected"), show_alert=True)
        return

    host_name = ",".join(selected_reboot_hosts)
    remaining = [h for h in reboot_hosts if h not in set(selected_reboot_hosts)]
    if remaining:
        await state.update_data(reboot_hosts=remaining, selected_reboot_hosts=[], critical_hosts=critical_hosts)
    else:
        await state.clear()

    from modules.ansible.executor import reboot_host_via_ansible
    await reboot_host_via_ansible(callback, host_name)
