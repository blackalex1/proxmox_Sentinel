import html
import logging
import shlex
import asyncio
import uuid
import re
import datetime
from aiogram import Router, F
from aiogram.types import CallbackQuery

from core.config import settings
from core.messages.auth import get_auth_text, get_ssh_alert_updated_text
from core.sender import safe_callback_answer, safe_edit_text

router = Router(name="core_ssh_alerts_router")

def get_kill_tree_cmd(pid: int) -> str:
    return (
        f"if [ ! -d '/proc/{pid}' ]; then echo 'No such process' >&2; exit 1; fi; "
        f"pids='{pid}'; "
        f"if command -v pgrep >/dev/null 2>&1; then "
        f"to_check='{pid}'; "
        f"while [ -n \"$to_check\" ]; do "
        f"next_check=''; "
        f"for p in $to_check; do "
        f"children=$(pgrep -P \"$p\" 2>/dev/null | tr '\\n' ' '); "
        f"if [ -n \"$children\" ]; then "
        f"pids=\"$pids $children\"; "
        f"next_check=\"$next_check $children\"; "
        f"fi; "
        f"done; "
        f"to_check=\"$next_check\"; "
        f"done; "
        f"else "
        f"to_check='{pid}'; "
        f"while [ -n \"$to_check\" ]; do "
        f"next_check=''; "
        f"for p in /proc/[0-9]*; do "
        f"curr_pid=${{p##*/}}; "
        f"[ -f \"$p/status\" ] || continue; "
        f"ppid=''; "
        f"while read -r label value; do "
        f"if [ \"$label\" = \"PPid:\" ]; then ppid=\"$value\"; break; fi; "
        f"done < \"$p/status\"; "
        f"if [ -n \"$ppid\" ]; then "
        f"case \" $to_check \" in "
        f"*\" $ppid \"*) "
        f"case \" $pids \" in "
        f"*\" $curr_pid \"*) ;; "
        f"*) "
        f"pids=\"$pids $curr_pid\"; "
        f"next_check=\"$next_check $curr_pid\"; "
        f";; "
        f"esac; "
        f";; "
        f"esac; "
        f"fi; "
        f"done; "
        f"to_check=\"$next_check\"; "
        f"done; "
        f"fi; "
        f"for p in $pids; do kill -9 \"$p\" 2>/dev/null; done"
    )

def get_ban_key_tree_cmd(fp: str) -> str:
    fp_q = shlex.quote(str(fp))
    return (
        f"temp_out=$(mktemp 2>/dev/null || echo '/tmp/tkey_$$'); "
        f"removed_any=0; "
        f"for path in /root/.ssh/authorized_keys /home/*/.ssh/authorized_keys; do "
        f"[ -f \"$path\" ] || continue; "
        f"removed_from_file=0; "
        f"> \"$temp_out\"; "
        f"while IFS= read -r line || [ -n \"$line\" ]; do "
        f"case \"$line\" in "
        f"\\#*|\"\") "
        f"echo \"$line\" >> \"$temp_out\"; "
        f"continue; "
        f";; "
        f"esac; "
        f"keygen_out=$(echo \"$line\" | ssh-keygen -l -f - 2>/dev/null); "
        f"if [ $? -eq 0 ] && echo \"$keygen_out\" | grep -F -q -- {fp_q}; then "
        f"removed_from_file=1; "
        f"removed_any=1; "
        f"echo \"DELETED_KEY:$path:$line\"; "
        f"continue; "
        f"fi; "
        f"echo \"$line\" >> \"$temp_out\"; "
        f"done < \"$path\"; "
        f"if [ $removed_from_file -eq 1 ]; then "
        f"cat \"$temp_out\" > \"$path\"; "
        f"fi; "
        f"done; "
        f"rm -f \"$temp_out\"; "
        f"if [ $removed_any -eq 1 ]; then "
        f"echo \"SUCCESS\"; "
        f"else "
        f"echo \"NOT_FOUND\"; "
        f"fi"
    )

def _is_no_such_process(err_str: str) -> bool:
    low = (err_str or "").lower()
    return "no such process" in low or "esrch" in low


async def _exec_target_sh(target: str, script: str, capture: bool = True, timeout: float = 15.0) -> tuple[bool, str, str, int]:
    """Run POSIX shell command on local host, LXC container (local or remote PVE), remote PVE host, or remote VPS."""
    from modules.proxmox.api import proxmox_manager

    parsed_lxc = proxmox_manager.parse_lxc_node_key(target)
    if target == "local":
        exec_args = ("sh", "-c", script)
    elif target.startswith("pve@"):
        host_id = target[4:]
        ok, stdout, stderr = await proxmox_manager.exec_host(host_id, [script], timeout=timeout)
        return ok, stdout or "", stderr or "", 0 if ok else 1
    elif parsed_lxc:
        hid, vmid = parsed_lxc
        if proxmox_manager.is_local_host(hid):
            exec_args = ("pct", "exec", str(vmid), "--", "sh", "-c", script)
        else:
            ok, stdout, stderr = await proxmox_manager.exec_lxc(hid, vmid, ["sh", "-c", script], timeout=timeout)
            return ok, stdout or "", stderr or "", 0 if ok else 1
    elif target.startswith("lxc_") or target.startswith("lxc@"):
        return False, "", "INVALID_LXC_ID", -1
    else:
        server = settings.find_remote_server(target)
        if not server:
            return False, "", get_auth_text("err_ssh_server_not_found", target=target), -1
        from core.remote_ssh import run_remote_ssh_cmd
        ok, stdout, stderr = await run_remote_ssh_cmd(server, [script])
        return ok, stdout or "", stderr or "", 0 if ok else 1

    from core.sys_utils import run_local_cmd

    rc, out_s, err_s, timed_out = await run_local_cmd(
        exec_args,
        timeout=timeout,
        capture_stdout=True if capture else None,
        capture_stderr=True if capture else None,
    )
    if timed_out:
        return False, "", get_auth_text("err_ssh_timeout", seconds=int(timeout)), -1
    return rc == 0, out_s, err_s, rc


@router.callback_query(F.data.startswith("termssh:"))
async def process_terminate_ssh(callback: CallbackQuery):
    if not callback.message or not hasattr(callback.message, "edit_text"):
        await safe_callback_answer(callback, get_auth_text("err_msg_unavailable"), show_alert=True)
        return

    # Разбираем target и sshd_pid
    # callback.data в формате: termssh:<target>:<pid>
    try:
        data_parts = callback.data.rsplit(":", 1)
        if len(data_parts) != 2:
            await safe_callback_answer(callback, get_auth_text("err_invalid_cb"), show_alert=True)
            return
        
        term_part, pid_str = data_parts
        _, target = term_part.split(":", 1)
        pid = int(pid_str)
    except Exception as e:
        logging.error("error_parsing_callback_data", callback.data, e)
        await safe_callback_answer(callback, get_auth_text("err_process_request"), show_alert=True)
        return

    logging.info("ssh_session_drop_request_target_pid", target, pid)

    success = False
    error_msg = ""
    is_dead = False

    try:
        cmd = get_kill_tree_cmd(pid)
        ok, _, stderr_str, rc = await _exec_target_sh(target, cmd, capture=True, timeout=15.0)
        if stderr_str == "INVALID_LXC_ID":
            await safe_callback_answer(callback, get_auth_text("err_invalid_lxc_id"), show_alert=True)
            return
        if ok:
            success = True
        elif _is_no_such_process(stderr_str):
            success = True
            is_dead = True
        else:
            error_msg = stderr_str.strip() or (f"exit code {rc}" if rc != -1 else get_auth_text("err_ssh_exec"))
    except Exception as e:
        logging.error("critical_error_dropping_ssh_session", e)
        error_msg = str(e)

    if success:
        if is_dead:
            logging.info("ssh_drop_ssh_session_on_was_already", pid, target)
            await safe_callback_answer(callback, get_auth_text("ssh_drop_already_closed_alert"), show_alert=True)
            status_text = get_auth_text("ssh_drop_already_closed_status")
        else:
            logging.info("ssh_drop_session_successfully_terminated_dropped", pid, target)
            await safe_callback_answer(callback, get_auth_text("ssh_drop_success_alert"), show_alert=True)
            status_text = get_auth_text("ssh_drop_success_status")
        
        # Обновляем текст сообщения, убираем клавиатуру
        orig_text = callback.message.html_text or html.escape(callback.message.text or "")
        new_text = get_ssh_alert_updated_text(orig_text, status_text)
        
        try:
            await safe_edit_text(callback.message, new_text, reply_markup=None, text_as_kwarg=True)
        except Exception as e:
            logging.error("error_updating_ssh_alert_message", e)
    else:
        logging.warning("failed_to_drop_ssh_session_on", pid, target, error_msg)
        await safe_callback_answer(callback, get_auth_text("ssh_drop_failed_alert", error=error_msg), show_alert=True)


@router.callback_query(F.data.startswith("bankey:"))
async def process_ban_ssh_key(callback: CallbackQuery):
    if not callback.message or not hasattr(callback.message, "edit_text"):
        await safe_callback_answer(callback, get_auth_text("err_msg_unavailable"), show_alert=True)
        return

    # Разбираем target и sshd_pid
    # callback.data в формате: bankey:<target>:<pid>
    try:
        data_parts = callback.data.rsplit(":", 1)
        if len(data_parts) != 2:
            await safe_callback_answer(callback, get_auth_text("err_invalid_cb"), show_alert=True)
            return
        
        term_part, pid_str = data_parts
        _, target = term_part.split(":", 1)
        pid = int(pid_str)
    except Exception as e:
        logging.error("error_parsing_callback_data", callback.data, e)
        await safe_callback_answer(callback, get_auth_text("err_process_request"), show_alert=True)
        return

    logging.info("ssh_key_block_request_target_pid", target, pid)

    # Получаем fingerprint и username из кэша в БД
    from core.db import get_state, set_state
    cache = await get_state("ssh_key_cache", {})
    cache_entry = cache.get(f"{target}:{pid}")
    if not cache_entry:
        await safe_callback_answer(callback, get_auth_text("ssh_key_cache_expired"), show_alert=True)
        return

    fingerprint, username = cache_entry

    # Сначала принудительно сбрасываем саму сессию
    try:
        kill_ok, _, kill_err, kill_rc = await _exec_target_sh(target, get_kill_tree_cmd(pid), capture=False, timeout=15.0)
        if kill_err != "INVALID_LXC_ID":
            from modules.proxmox.api import proxmox_manager
            parsed_lxc = proxmox_manager.parse_lxc_node_key(target)
            if target == "local" or target.startswith("pve@"):
                logging.info("ssh_drop_ssh_session_on_terminated_before", pid, target, kill_rc)
            elif parsed_lxc:
                logging.info("ssh_drop_ssh_session_in_lxc_terminated", pid, parsed_lxc[1], kill_rc)
            else:
                logging.info("ssh_drop_ssh_session_on_vps_terminated", pid, target, kill_ok)
    except Exception as e:
        logging.error("error_dropping_session_before_key_ban", e)

    success_ban = False
    error_msg = ""
    stdout_str = ""

    try:
        cmd_ban = get_ban_key_tree_cmd(fingerprint)
        ok_ban, out_raw, err_raw, rc_ban = await _exec_target_sh(target, cmd_ban, capture=True, timeout=20.0)
        if err_raw == "INVALID_LXC_ID":
            await safe_callback_answer(callback, get_auth_text("err_invalid_lxc_id"), show_alert=True)
            return
        stdout_str = out_raw.strip()
        stderr_str = err_raw.strip()
        if ok_ban and "SUCCESS" in stdout_str:
            success_ban = True
        elif "NOT_FOUND" in stdout_str:
            error_msg = get_auth_text("ssh_key_not_found_authkeys")
        else:
            error_msg = stderr_str or stdout_str or (f"exit code {rc_ban}" if rc_ban != -1 else get_auth_text("err_ban_script_exec"))
    except Exception as e:
        logging.error("error_blocking_ssh_key", e)
        error_msg = str(e)

    if success_ban:
        # Извлекаем пути и тела удаленных ключей из stdout_str
        deleted_entries = []
        for line in stdout_str.splitlines():
            if line.startswith("DELETED_KEY:"):
                parts = line.split(":", 2)
                if len(parts) == 3:
                    _, path, k_body = parts
                    deleted_entries.append((path.strip(), k_body.strip()))
        
        # Сохраняем заблокированные ключи в БД для Центра блокировок
        if deleted_entries:
            try:
                import uuid
                import re
                import datetime
                banned_keys = await get_state("banned_ssh_keys", [])
                
                for path, k_body in deleted_entries:
                    key_id = str(uuid.uuid4())[:8]
                    
                    # Извлекаем имя пользователя из пути для красивого отображения в панели
                    match = re.search(r'/home/([^/]+)/', path)
                    entry_username = "root"
                    if match:
                        entry_username = match.group(1)
                    elif "/root/" in path:
                        entry_username = "root"
                    else:
                        entry_username = username or "root"
                    
                    banned_keys.append({
                        "id": key_id,
                        "target": target,
                        "username": entry_username,
                        "fingerprint": fingerprint,
                        "key_body": k_body,
                        "keys_path": path,
                        "banned_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    })
                    logging.info("banned_key_for_on_saved_in_db", fingerprint, entry_username, target, key_id, path)
                    
                await set_state("banned_ssh_keys", banned_keys)
            except Exception as e:
                logging.error("error_saving_banned_key_in_db", e)

        await safe_callback_answer(callback, get_auth_text("ssh_key_banned_alert"), show_alert=True)
        # Показываем только последние 12 символов отпечатка для наглядности
        short_fp = fingerprint[-12:] if len(fingerprint) > 12 else fingerprint
        status_text = get_auth_text("ssh_key_banned_status", short_fp=short_fp)
        
        orig_text = callback.message.html_text or html.escape(callback.message.text or "")
        new_text = get_ssh_alert_updated_text(orig_text, status_text)
        
        try:
            await safe_edit_text(callback.message, new_text, reply_markup=None, text_as_kwarg=True)
        except Exception as e:
            logging.error("error_updating_message_after_key_blocking", e)
    else:
        logging.warning("failed_to_block_ssh_key_on", fingerprint, target, error_msg)
        await safe_callback_answer(callback, get_auth_text("ssh_key_ban_failed_alert", error=error_msg), show_alert=True)
