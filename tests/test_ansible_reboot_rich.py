import asyncio
import os
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BufferedInputFile, CallbackQuery, InlineKeyboardMarkup

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "bot")))

import core.rich as rich_mod
from core.rich import (
    DisabledButton,
    InputRichBlockButtons,
    InputRichBlockDetails,
    InputRichBlockDocument,
    InputRichBlockTable,
    InputRichMessage,
    RichTextButton,
    build_inline_button,
    build_rich_button,
    strip_custom_emojis_from_markup,
    strip_custom_emojis_from_rich_message,
)
from core.runtime_state import ansible_reboot_sessions, get_ansible_reboot_session


@pytest.fixture(autouse=True)
def _reset_emoji_runtime_and_sessions():
    rich_mod._runtime_custom_emoji_enabled = True
    ansible_reboot_sessions.clear()
    yield
    rich_mod._runtime_custom_emoji_enabled = True
    ansible_reboot_sessions.clear()


def test_detect_critical_reboot_hosts(tmp_path):
    from core.config import settings
    from modules.ansible.handlers.setup_common import detect_critical_reboot_hosts

    hosts_ini = tmp_path / "hosts.ini"
    hosts_ini.write_text(
        "[proxmox_host]\n"
        "pve_main ansible_host=192.168.1.100\n"
        "[vps_servers]\n"
        "vps_eu ansible_host=198.51.100.50\n"
        "[lxc_containers]\n"
        "lxc_102 ansible_host=10.10.10.102\n",
        encoding="utf-8",
    )

    with settings.override(proxmox_host="192.168.1.100:8006"):
        critical = detect_critical_reboot_hosts(
            ["proxmox", "pve_main", "vps_eu", "lxc_102"],
            playbooks_dir=str(tmp_path),
        )

    assert critical == {"proxmox", "pve_main"}


def test_build_ansible_reboot_rich_message_variant1_plus_states():
    from modules.ansible.keyboards import build_ansible_reboot_rich_message

    hosts = ["proxmox", "vps-de-1", "lxc-102"]
    statuses = {"proxmox": "pending", "vps-de-1": "rebooting", "lxc-102": "done"}
    doc = BufferedInputFile(b"x" * 4000, filename="ansible_log.txt")

    msg = build_ansible_reboot_rich_message(
        filename="update_servers.yml",
        target_text="на <b>всех хостах</b>",
        returncode=0,
        full_log="x" * 4000,
        reboot_hosts=hosts,
        host_statuses=statuses,
        critical_hosts={"proxmox"},
        doc_media=doc,
        log_char_count=4000,
        use_custom_emoji=True,
    )

    assert isinstance(msg, InputRichMessage)
    doc_blocks = [b for b in msg.blocks if isinstance(b, InputRichBlockDocument)]
    assert len(doc_blocks) == 1
    assert "4000" in str(doc_blocks[0].caption.text)

    table_blocks = [b for b in msg.blocks if isinstance(b, InputRichBlockTable)]
    assert len(table_blocks) == 1
    rows = table_blocks[0].cells
    assert len(rows) == 4  # header + 3 hosts

    # Critical node row has danger action button
    proxmox_btn = rows[1][2].text[0].button
    assert proxmox_btn.style == "danger"
    assert proxmox_btn.callback_data == "ansible_rb:0"

    # Rebooting & done rows have disabled buttons without callback_data
    vps_btn = rows[2][2].text[0].button
    lxc_btn = rows[3][2].text[0].button
    assert isinstance(vps_btn.disabled, DisabledButton)
    assert vps_btn.callback_data is None
    assert isinstance(lxc_btn.disabled, DisabledButton)
    assert lxc_btn.callback_data is None

    # Critical notice paragraph present
    assert any("proxmox" in str(b) for b in msg.blocks)

    # Short log without doc_media uses collapsible details block
    msg_short = build_ansible_reboot_rich_message(
        filename="update_servers.yml",
        target_text="на <b>всех хостах</b>",
        returncode=0,
        full_log="PLAY RECAP ok",
        reboot_hosts=["vps-de-1"],
        host_statuses={"vps-de-1": "done"},
        critical_hosts=set(),
        doc_media=None,
    )
    assert any(isinstance(b, InputRichBlockDetails) for b in msg_short.blocks)
    btn_blocks = [b for b in msg_short.blocks if isinstance(b, InputRichBlockButtons)]
    assert len(btn_blocks) == 2
    assert isinstance(btn_blocks[0].buttons[0].disabled, DisabledButton)
    assert btn_blocks[0].buttons[0].style == "success"


def test_emoji_auto_fallback_helpers():
    markup = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                build_inline_button("Перезагрузить", callback_data="x", emoji_key="refresh", style="danger", use_custom_emoji=True),
                build_inline_button("Готово", emoji_key="check", disabled=True, use_custom_emoji=True),
            ]
        ]
    )
    assert markup.inline_keyboard[0][0].icon_custom_emoji_id is not None

    stripped_markup = strip_custom_emojis_from_markup(markup)
    assert stripped_markup.inline_keyboard[0][0].icon_custom_emoji_id is None
    assert stripped_markup.inline_keyboard[0][0].text.startswith("🔄")
    assert stripped_markup.inline_keyboard[0][1].icon_custom_emoji_id is None
    assert stripped_markup.inline_keyboard[0][1].text.startswith("✔️")
    assert isinstance(stripped_markup.inline_keyboard[0][1].disabled, DisabledButton)

    from modules.ansible.keyboards import build_ansible_reboot_rich_message

    rich_msg = build_ansible_reboot_rich_message(
        filename="update_servers.yml",
        target_text="all",
        returncode=0,
        full_log="ok",
        reboot_hosts=["proxmox"],
        host_statuses={"proxmox": "pending"},
        critical_hosts={"proxmox"},
        use_custom_emoji=True,
    )
    stripped_rich = strip_custom_emojis_from_rich_message(rich_msg)
    table_blk = next(b for b in stripped_rich.blocks if isinstance(b, InputRichBlockTable))
    rich_btn = table_blk.cells[1][2].text[0].button
    assert isinstance(rich_btn.text, str)
    assert rich_btn.text.startswith("⚠️")


@pytest.mark.asyncio
async def test_sender_auto_fallback_on_custom_emoji_error(monkeypatch):
    from core import sender as sender_mod

    monkeypatch.setattr(sender_mod, "_throttle_chat", AsyncMock())
    monkeypatch.setattr(sender_mod, "HAS_RICH_API", True)

    calls = []

    async def fake_dispatch(rich_message, chat_id, reply_markup, ephemeral_params):
        calls.append(rich_message)
        if len(calls) == 1:
            raise TelegramBadRequest(method=MagicMock(), message="Bad Request: BUTTON_ICON_CUSTOM_EMOJI_INVALID")
        return MagicMock(message_id=777)

    monkeypatch.setattr(sender_mod, "_dispatch_send_rich", fake_dispatch)

    rich_btn = build_rich_button("Reboot", callback_data="r", emoji_key="refresh", use_custom_emoji=True)
    msg = InputRichMessage(blocks=[InputRichBlockButtons(buttons=[rich_btn])])

    res = await sender_mod.send_rich_message(12345, msg)
    assert res.message_id == 777
    assert len(calls) == 2
    assert rich_mod.is_custom_emoji_enabled() is False
    retried_btn = calls[1].blocks[0].buttons[0]
    assert isinstance(retried_btn.text, str)
    assert retried_btn.text.startswith("🔄")


@pytest.mark.asyncio
async def test_execute_ansible_playbook_variant1_plus_and_reboot_session(tmp_path):
    from core.config import settings
    from modules.ansible.executor import execute_ansible_playbook, run_reboot_hosts_for_session
    from modules.ansible.handlers.playbooks import process_ansible_rich_reboot_safe

    pb = tmp_path / "update_servers.yml"
    pb.write_text("- hosts: all\n", encoding="utf-8")
    rb = tmp_path / "reboot_server.yml"
    rb.write_text("- hosts: all\n", encoding="utf-8")
    ini = tmp_path / "hosts.ini"
    ini.write_text("proxmox ansible_host=192.168.1.100\nvps-de-1 ansible_host=198.51.100.20\n", encoding="utf-8")

    long_stdout = ("changed: [proxmox] => ok\n" * 200) + (
        'ok: [proxmox] => {"msg": "Reboot required on proxmox"}\n'
        'ok: [vps-de-1] => {"msg": "Reboot required on vps-de-1"}\n'
    )

    mock_proc_update = MagicMock()
    mock_proc_update.returncode = 0
    mock_proc_update.communicate = AsyncMock(return_value=(long_stdout.encode("utf-8"), b""))

    mock_proc_reboot = MagicMock()
    mock_proc_reboot.returncode = 0
    mock_proc_reboot.communicate = AsyncMock(return_value=(b"ok: [vps-de-1]", b""))

    storage = MemoryStorage()
    fsm_key = StorageKey(bot_id=1, chat_id=555, user_id=555)
    state = FSMContext(storage=storage, key=fsm_key)
    await state.set_data({"playbook_path": str(pb), "real_filename": "update_servers.yml"})

    status_msg = MagicMock()
    status_msg.chat.id = 555
    status_msg.message_id = 100
    status_msg.delete = AsyncMock()

    cb = MagicMock(spec=CallbackQuery)
    cb.message = status_msg
    cb.answer = AsyncMock()
    cb.message.edit_text = AsyncMock()

    sent_doc_block = MagicMock()
    sent_doc_block.type = "document"
    sent_doc_block.document = MagicMock(file_id="FILE_ID_123")
    sent_msg_obj = MagicMock()
    sent_msg_obj.message_id = 200
    sent_msg_obj.rich_message = MagicMock(blocks=[sent_doc_block])

    mock_send_rich = AsyncMock(return_value=sent_msg_obj)
    mock_edit_rich = AsyncMock()

    with settings.override(proxmox_host="192.168.1.100:8006", ansible_playbooks_dir=str(tmp_path)), \
         patch("modules.ansible.inventory.generate_ansible_hosts_ini", return_value=True), \
         patch("modules.ansible.executor.asyncio.create_subprocess_exec", new=AsyncMock(return_value=mock_proc_update)), \
         patch("modules.ansible.executor.send_rich_message", mock_send_rich), \
         patch("modules.ansible.executor.edit_rich_message", mock_edit_rich):
        await execute_ansible_playbook(cb, state, limit_host=None)

    status_msg.delete.assert_awaited_once()
    mock_send_rich.assert_awaited_once()
    sent_rich_msg = mock_send_rich.call_args.args[1]
    assert isinstance(sent_rich_msg, InputRichMessage)
    assert any(isinstance(b, InputRichBlockDocument) for b in sent_rich_msg.blocks)

    session = get_ansible_reboot_session(555, 200)
    assert session is not None
    assert session["hosts"] == ["proxmox", "vps-de-1"]
    assert session["critical_hosts"] == {"proxmox"}
    assert session["doc_file_id"] == "FILE_ID_123"

    # Click "Reboot safe" in table -> reboots only vps-de-1, leaves proxmox pending
    cb_safe = MagicMock(spec=CallbackQuery)
    cb_safe.data = "ansible_rb_safe"
    cb_safe.message = MagicMock()
    cb_safe.message.chat.id = 555
    cb_safe.message.message_id = 200
    cb_safe.answer = AsyncMock()

    spawned = []
    with patch("modules.ansible.handlers.playbooks.edit_rich_message", mock_edit_rich), \
         patch("modules.ansible.handlers.playbooks.spawn_background_task", side_effect=lambda coro, name=None: spawned.append(coro)):
        await process_ansible_rich_reboot_safe(cb_safe)

    assert session["statuses"]["vps-de-1"] == "rebooting"
    assert session["statuses"]["proxmox"] == "pending"
    assert len(spawned) == 1

    with settings.override(proxmox_host="192.168.1.100:8006", ansible_playbooks_dir=str(tmp_path)), \
         patch("modules.ansible.inventory.generate_ansible_hosts_ini", return_value=True), \
         patch("modules.ansible.executor.asyncio.create_subprocess_exec", new=AsyncMock(return_value=mock_proc_reboot)) as exec_mock, \
         patch("modules.ansible.executor.edit_rich_message", mock_edit_rich):
        await spawned[0]

    assert "--limit" in exec_mock.call_args.args
    limit_idx = exec_mock.call_args.args.index("--limit")
    assert exec_mock.call_args.args[limit_idx + 1] == "vps-de-1"
    assert session["statuses"]["vps-de-1"] == "done"
    assert session["statuses"]["proxmox"] == "pending"

    # Verify doc_file_id was preserved in the edit_rich_message call
    last_edited_msg = mock_edit_rich.call_args.args[2]
    doc_blocks = [b for b in last_edited_msg.blocks if isinstance(b, InputRichBlockDocument)]
    assert len(doc_blocks) == 1
    assert doc_blocks[0].document.media == "FILE_ID_123"


@pytest.mark.asyncio
async def test_execute_ansible_playbook_rich_fallback_to_document_keyboard(tmp_path):
    from core.config import settings
    from modules.ansible.executor import execute_ansible_playbook
    from modules.ansible.handlers.playbooks import AnsibleState

    pb = tmp_path / "update_servers.yml"
    pb.write_text("- hosts: all\n", encoding="utf-8")

    long_stdout = ("changed: [vps1] => ok\n" * 200) + 'ok: [vps1] => {"msg": "Reboot required on vps1"}\n'
    mock_proc = MagicMock()
    mock_proc.returncode = 0
    mock_proc.communicate = AsyncMock(return_value=(long_stdout.encode("utf-8"), b""))

    storage = MemoryStorage()
    state = FSMContext(storage=storage, key=StorageKey(bot_id=1, chat_id=888, user_id=888))
    await state.set_data({"playbook_path": str(pb), "real_filename": "update_servers.yml"})

    status_msg = MagicMock()
    status_msg.chat.id = 888
    status_msg.message_id = 300
    status_msg.delete = AsyncMock()
    status_msg.answer_document = AsyncMock()

    cb = MagicMock(spec=CallbackQuery)
    cb.message = status_msg
    cb.answer = AsyncMock()
    cb.message.edit_text = AsyncMock()

    with settings.override(ansible_playbooks_dir=str(tmp_path)), \
         patch("modules.ansible.inventory.generate_ansible_hosts_ini", return_value=True), \
         patch("modules.ansible.executor.asyncio.create_subprocess_exec", new=AsyncMock(return_value=mock_proc)), \
         patch("modules.ansible.executor.send_rich_message", AsyncMock(side_effect=TelegramBadRequest(method=MagicMock(), message="Unsupported"))):
        await execute_ansible_playbook(cb, state, limit_host=None)

    status_msg.answer_document.assert_awaited_once()
    assert await state.get_state() == AnsibleState.waiting_for_reboot.state


def test_outbox_save_load_rich_message_with_buffered_document(tmp_path):
    from core.outbox import ResilientOutbox
    from modules.ansible.keyboards import build_ansible_reboot_rich_message

    ob = ResilientOutbox(outbox_file=str(tmp_path / "queue.json"), load_disk=False)
    rich_msg = build_ansible_reboot_rich_message(
        filename="update_servers.yml",
        target_text="all",
        returncode=0,
        full_log="long log",
        reboot_hosts=["proxmox"],
        host_statuses={"proxmox": "pending"},
        critical_hosts={"proxmox"},
        doc_media=BufferedInputFile(b"hello log", filename="ansible.txt"),
        log_char_count=9,
    )
    ob.enqueue_raw({"chat_id": 123, "text": rich_msg, "kwargs": {}, "timestamp": 1700000000.0}, persist=True)

    ob2 = ResilientOutbox(outbox_file=str(tmp_path / "queue.json"), load_disk=True)
    assert ob2.pending_count() == 1
    restored = ob2.get_pending_snapshot()[0]["text"]
    assert isinstance(restored, InputRichMessage)
