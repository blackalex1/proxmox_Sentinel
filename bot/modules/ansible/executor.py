import asyncio
import os
import html
import logging
import re
from typing import Any, Optional
from aiogram import types
from aiogram.types import BufferedInputFile, InlineKeyboardMarkup
from aiogram.fsm.context import FSMContext
from core.config import settings
from core.rich import HAS_RICH_API, HAS_RICH_BUTTONS_API, HAS_RICH_DOCUMENT_API
from core.runtime_state import (
    active_ansible_targets,
    get_ansible_reboot_session,
    register_ansible_reboot_session,
)
from core.sender import edit_rich_message, send_rich_message
from modules.ansible.keyboards import (
    build_ansible_reboot_rich_message,
    get_ansible_main_keyboard,
    get_ansible_reboot_keyboard,
)
from modules.ansible.handlers.setup_common import (
    detect_critical_reboot_hosts,
    resolve_ansible_target_ips,
    validate_ansible_limit,
    validate_playbook_in_dir,
)
from core.messages.ansible import (
    get_ansible_exec_caption_text,
    get_ansible_exec_report_text,
    get_ansible_exec_system_error_text,
    get_ansible_invalid_host_text,
    get_ansible_invalid_param_text,
    get_ansible_run_start_text,
    get_ansible_run_success_text,
    get_ansible_run_failed_text,
    get_ansible_target_text,
    get_ansible_text,
    get_ansible_reboot_start_text,
    get_ansible_reboot_success_text,
    get_ansible_reboot_failed_text,
)


def _find_inventory_path(playbooks_dir: str) -> Optional[str]:
    for f in ("hosts.ini", "inventory", "hosts"):
        p = os.path.join(playbooks_dir, f)
        if os.path.exists(p):
            return p
    return None


def _extract_rich_document_file_id(msg_obj: Any) -> Optional[str]:
    """Извлекает file_id документа из Rich-ответа Telegram для последующих edit_rich_message."""
    rich_msg = getattr(msg_obj, "rich_message", None)
    blocks = getattr(rich_msg, "blocks", None) if rich_msg is not None else None
    if not blocks:
        return None
    for blk in blocks:
        if getattr(blk, "type", None) == "document":
            doc = getattr(blk, "document", None)
            fid = getattr(doc, "file_id", None) if doc is not None else None
            if fid:
                return str(fid)
    return None


async def _run_playbook_subprocess(cmd: list[str], cwd: str, timeout: float = 600.0) -> tuple[int, str, str]:
    """Запускает ansible-playbook в подпроцессе с таймаутом и возвращает (returncode, stdout, stderr)."""
    from core.sys_utils import run_local_cmd

    rc, out_s, err_s, timed_out = await run_local_cmd(cmd, timeout=timeout, cwd=cwd)
    if timed_out:
        raise TimeoutError(f"Ansible playbook execution timed out after {int(timeout)}s")
    return int(rc or 0), out_s, err_s

async def execute_ansible_playbook(message_or_callback, state: FSMContext, limit_host: str = None):
    data = await state.get_data()
    playbook_path = data.get('playbook_path')
    real_filename = data.get('real_filename')
    await state.clear()

    if not playbook_path:
        return

    playbooks_dir = settings.get_ansible_playbooks_dir()
    try:
        playbook_path = validate_playbook_in_dir(playbook_path, playbooks_dir)
        limit_host = validate_ansible_limit(limit_host)
    except ValueError as err:
        err_html = get_ansible_invalid_param_text(err)
        if isinstance(message_or_callback, types.Message):
            await message_or_callback.answer(err_html, parse_mode="HTML")
        else:
            await message_or_callback.answer(str(err), show_alert=True)
        return

    # Поиск файла инвентаризации
    inventory_path = _find_inventory_path(playbooks_dir)

    cmd = ["ansible-playbook", playbook_path]
    if inventory_path:
        cmd.extend(["-i", inventory_path])

    if limit_host:
        cmd.extend(["--limit", limit_host])

    target_text = get_ansible_target_text(limit_host)
    start_text = get_ansible_run_start_text(real_filename or "", target_text)

    if isinstance(message_or_callback, types.Message):
        status_msg = await message_or_callback.answer(start_text, parse_mode="HTML")
    else:
        status_msg = message_or_callback.message
        await message_or_callback.message.edit_text(start_text, parse_mode="HTML")
        await message_or_callback.answer(get_ansible_text("exec_starting_toast"))

    # Регенерируем/обновляем hosts.ini для актуализации путей и хостов
    from modules.ansible.inventory import generate_ansible_hosts_ini
    await asyncio.to_thread(generate_ansible_hosts_ini, playbooks_dir)

    running_targets = await asyncio.to_thread(resolve_ansible_target_ips, limit_host, playbooks_dir)
    active_ansible_targets.update(running_targets)

    try:
        returncode, output, err_output = await _run_playbook_subprocess(cmd, cwd=playbooks_dir, timeout=600.0)

        full_log = output
        if err_output:
            full_log += "\n\n=== ERRRORS ===\n" + err_output

        full_log_escaped = html.escape(full_log)

        # Поиск хостов, требующих перезагрузки
        reboot_hosts: list[str] = []
        if real_filename == 'update_servers.yml' and returncode == 0:
            for line in output.splitlines():
                m = re.search(r'Reboot required on\s+([a-zA-Z0-9_\-\.]+)', line)
                if m:
                    h_name = m.group(1).strip()
                    if h_name not in reboot_hosts:
                        reboot_hosts.append(h_name)

        critical_hosts = detect_critical_reboot_hosts(reboot_hosts, playbooks_dir) if reboot_hosts else set()

        # Вариант 1+: при наличии хостов для ребута отправляем Rich-таблицу с действиями (и документом при длинном логе)
        if reboot_hosts and HAS_RICH_API and HAS_RICH_BUTTONS_API:
            host_statuses = {h: "pending" for h in reboot_hosts}
            use_doc_block = len(full_log_escaped) > 3500 and HAS_RICH_DOCUMENT_API
            doc_file = (
                BufferedInputFile(full_log.encode("utf-8"), filename=f"ansible_log_{real_filename or 'output'}.txt")
                if use_doc_block
                else None
            )
            rich_msg = build_ansible_reboot_rich_message(
                filename=real_filename or "",
                target_text=target_text,
                returncode=returncode,
                full_log=full_log,
                reboot_hosts=reboot_hosts,
                host_statuses=host_statuses,
                critical_hosts=critical_hosts,
                doc_media=doc_file,
                log_char_count=len(full_log),
            )
            if rich_msg is not None:
                chat_id = status_msg.chat.id
                sent_msg = None
                try:
                    if use_doc_block:
                        try:
                            await status_msg.delete()
                        except Exception:
                            pass
                        sent_msg = await send_rich_message(chat_id, rich_msg)
                    else:
                        sent_msg = await edit_rich_message(chat_id, status_msg.message_id, rich_msg)
                    target_msg_id = getattr(sent_msg, "message_id", None) or getattr(status_msg, "message_id", None)
                    if target_msg_id:
                        register_ansible_reboot_session(
                            chat_id,
                            target_msg_id,
                            {
                                "lock": asyncio.Lock(),
                                "hosts": list(reboot_hosts),
                                "statuses": host_statuses,
                                "critical_hosts": set(critical_hosts),
                                "filename": real_filename or "",
                                "target_text": target_text,
                                "returncode": returncode,
                                "full_log": full_log,
                                "log_char_count": len(full_log),
                                "doc_file_id": _extract_rich_document_file_id(sent_msg),
                            },
                        )
                    return
                except Exception as rich_err:
                    logging.warning("Rich reboot table delivery failed, falling back to inline markup: %s", rich_err)

        # Фолбэк (если нет хостов на ребут, либо старый Bot API без Rich-кнопок/документов)
        keyboard = get_ansible_main_keyboard()
        if reboot_hosts:
            from modules.ansible.handlers.playbooks import AnsibleState
            await state.set_state(AnsibleState.waiting_for_reboot)
            await state.update_data(
                reboot_hosts=reboot_hosts,
                selected_reboot_hosts=[],
                critical_hosts=list(critical_hosts),
            )
            keyboard = get_ansible_reboot_keyboard(reboot_hosts, [], critical_hosts=critical_hosts)

        if len(full_log_escaped) > 3500:
            logfile = BufferedInputFile(full_log.encode("utf-8"), filename=f"ansible_log_{real_filename or 'output'}.txt")
            try:
                await status_msg.delete()
            except Exception:
                pass

            caption = get_ansible_exec_caption_text(real_filename or "", target_text, returncode, reboot_hosts)

            if isinstance(message_or_callback, types.Message):
                await message_or_callback.answer_document(
                    document=logfile,
                    caption=caption,
                    parse_mode="HTML",
                    reply_markup=keyboard,
                )
            else:
                await status_msg.answer_document(
                    document=logfile,
                    caption=caption,
                    parse_mode="HTML",
                    reply_markup=keyboard,
                )
        else:
            text = get_ansible_exec_report_text(real_filename or "", target_text, returncode, full_log_escaped, reboot_hosts)

            await status_msg.edit_text(
                text,
                parse_mode="HTML",
                reply_markup=keyboard,
            )

    except Exception as e:
        logging.error(f"Ansible run error: {e}")
        await status_msg.edit_text(
            get_ansible_exec_system_error_text(e),
            parse_mode="HTML",
            reply_markup=get_ansible_main_keyboard(),
        )
    finally:
        for ip in running_targets:
            active_ansible_targets.discard(ip)

def remove_reboot_button(reply_markup, host_name: str):
    if not reply_markup or not reply_markup.inline_keyboard:
        return reply_markup

    hosts_to_remove = {h.strip() for h in host_name.split(",")}
    remaining_hosts = []
    for row in reply_markup.inline_keyboard:
        for btn in row:
            cb_data = btn.callback_data or ""
            if cb_data.startswith("ansible_reboot_host:"):
                h = cb_data.split("ansible_reboot_host:", 1)[1]
                if h not in hosts_to_remove:
                    remaining_hosts.append(h)
            elif cb_data.startswith("ansible_toggle_reboot:"):
                h = cb_data.split("ansible_toggle_reboot:", 1)[1]
                if h not in hosts_to_remove:
                    remaining_hosts.append(h)

    if remaining_hosts:
        critical_hosts = detect_critical_reboot_hosts(remaining_hosts, settings.get_ansible_playbooks_dir())
        return get_ansible_reboot_keyboard(remaining_hosts, [], critical_hosts=critical_hosts)

    control_cbs = {
        "ansible_reboot_selected",
        "ansible_reboot_safe",
        "ansible_reboot_all",
        "ansible_reboot_none",
    }
    new_rows = []
    for row in reply_markup.inline_keyboard:
        new_row = []
        for btn in row:
            cb_data = btn.callback_data or ""
            if cb_data.startswith(("ansible_reboot_host:", "ansible_toggle_reboot:")) or cb_data in control_cbs:
                continue
            if getattr(btn, "disabled", None) is not None and btn.callback_data is None:
                continue
            new_row.append(btn)
        if new_row:
            new_rows.append(new_row)

    return InlineKeyboardMarkup(inline_keyboard=new_rows)


async def run_reboot_hosts_for_session(chat_id: int, message_id: int, targets: list[str]) -> None:
    """Выполняет reboot_server.yml для выбранных хостов и обновляет таблицу статуса в Rich-сообщении."""
    session = get_ansible_reboot_session(chat_id, message_id)
    if not session or not targets:
        return

    playbooks_dir = settings.get_ansible_playbooks_dir()
    host_limit = ",".join(targets)
    try:
        validated_limit = validate_ansible_limit(host_limit) or ""
    except ValueError as err:
        logging.warning("Invalid reboot limit %r: %s", host_limit, err)
        async with session["lock"]:
            for h in targets:
                session["statuses"][h] = "failed"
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
            except Exception as edit_err:
                logging.debug("Failed updating reboot table after validation error: %s", edit_err)
        await send_rich_message(chat_id, get_ansible_invalid_host_text(err))
        return

    if not validated_limit:
        return

    playbook_path = os.path.abspath(os.path.join(playbooks_dir, "reboot_server.yml"))
    inventory_path = _find_inventory_path(playbooks_dir)
    cmd = ["ansible-playbook", playbook_path, "--limit", validated_limit]
    if inventory_path:
        cmd.extend(["-i", inventory_path])

    from modules.ansible.inventory import generate_ansible_hosts_ini
    await asyncio.to_thread(generate_ansible_hosts_ini, playbooks_dir)
    running_targets = await asyncio.to_thread(resolve_ansible_target_ips, validated_limit, playbooks_dir)
    active_ansible_targets.update(running_targets)

    new_status = "failed"
    err_detail = ""
    try:
        returncode, output, err_output = await _run_playbook_subprocess(cmd, cwd=playbooks_dir, timeout=600.0)
        if returncode == 0:
            new_status = "done"
        else:
            err_detail = (err_output or output)[:1000]
            logging.error("Failed to reboot %s: %s\n\n=== ERRORS ===\n%s", validated_limit, output, err_output)
    except Exception as e:
        err_detail = str(e)
        logging.error("Error rebooting hosts %s: %s", validated_limit, e)
    finally:
        for ip in running_targets:
            active_ansible_targets.discard(ip)

    async with session["lock"]:
        for h in targets:
            session["statuses"][h] = new_status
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
        except Exception as edit_err:
            logging.error("Failed to refresh rich reboot table (%s:%s): %s", chat_id, message_id, edit_err)

    if new_status == "failed" and err_detail:
        try:
            await send_rich_message(chat_id, get_ansible_reboot_failed_text(validated_limit, err_detail))
        except Exception:
            pass


async def reboot_host_via_ansible(message_or_callback, host_name: str):
    playbooks_dir = settings.get_ansible_playbooks_dir()
    try:
        host_name = validate_ansible_limit(host_name) or ""
    except ValueError as err:
        err_html = get_ansible_invalid_host_text(err)
        if isinstance(message_or_callback, types.CallbackQuery):
            await message_or_callback.answer(str(err), show_alert=True)
        else:
            await message_or_callback.answer(err_html, parse_mode="HTML")
        return

    if not host_name:
        return

    playbook_path = os.path.abspath(os.path.join(playbooks_dir, 'reboot_server.yml'))

    inventory_path = _find_inventory_path(playbooks_dir)

    cmd = ["ansible-playbook", playbook_path, "--limit", host_name]
    if inventory_path:
        cmd.extend(["-i", inventory_path])

    reboot_start_msg = get_ansible_reboot_start_text(host_name)
    if isinstance(message_or_callback, types.CallbackQuery):
        # Убираем кнопки перезагруженных хостов из клавиатуры оригинального сообщения
        try:
            old_markup = message_or_callback.message.reply_markup
            if old_markup:
                new_markup = remove_reboot_button(old_markup, host_name)
                await message_or_callback.message.edit_reply_markup(reply_markup=new_markup)
        except Exception:
            pass

        status_msg = await message_or_callback.message.answer(reboot_start_msg, parse_mode="HTML")
        try:
            await message_or_callback.answer()
        except Exception:
            pass
    else:
        status_msg = await message_or_callback.answer(reboot_start_msg, parse_mode="HTML")

    # Регенерируем/обновляем hosts.ini для актуализации путей и хостов
    from modules.ansible.inventory import generate_ansible_hosts_ini
    await asyncio.to_thread(generate_ansible_hosts_ini, playbooks_dir)

    running_targets = await asyncio.to_thread(resolve_ansible_target_ips, host_name, playbooks_dir)
    active_ansible_targets.update(running_targets)

    try:
        returncode, output, err_output = await _run_playbook_subprocess(cmd, cwd=playbooks_dir, timeout=600.0)

        if returncode == 0:
            succ_msg = get_ansible_reboot_success_text(host_name)
            await status_msg.edit_text(
                succ_msg,
                parse_mode="HTML",
                reply_markup=get_ansible_main_keyboard()
            )
        else:
            full_log = output + "\n\n=== ERRRORS ===\n" + err_output
            logging.error(f"Failed to reboot {host_name}: {full_log}")
            err_msg = get_ansible_reboot_failed_text(host_name, (err_output or output)[:1000])
            await status_msg.edit_text(
                err_msg,
                parse_mode="HTML",
                reply_markup=get_ansible_main_keyboard()
            )
    except Exception as e:
        logging.error(f"Error rebooting hosts {host_name}: {e}")
        err_msg = get_ansible_reboot_failed_text(host_name, str(e))
        await status_msg.edit_text(
            err_msg,
            parse_mode="HTML",
            reply_markup=get_ansible_main_keyboard()
        )

    finally:
        for ip in running_targets:
            active_ansible_targets.discard(ip)
