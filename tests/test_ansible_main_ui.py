from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardMarkup,
    InputRichBlockButtons,
    InputRichBlockFooter,
    InputRichBlockParagraph,
    InputRichBlockSectionHeading,
    InputRichBlockTable,
    InputRichMessage,
    RichTextButton,
)

from core import rich as rich_mod
from core.config import settings
from core.messages.ansible import (
    build_ansible_main_rich_message,
    build_ansible_setup_rich_message,
)
from core.messages.i18n import translator
from core.rich import strip_custom_emojis_from_rich_message
from modules.ansible.handlers.playbooks import (
    AnsibleState,
    ask_for_host,
    process_ansible_main,
    process_ansible_pb_page,
)
from modules.ansible.handlers.setup import process_ansible_setup_menu
from modules.ansible.keyboards import (
    collect_ansible_playbooks,
    encode_ansible_run_cb,
    resolve_ansible_playbook_file,
)


@pytest.fixture(autouse=True)
def _restore_locale_and_emoji():
    orig_lang = translator.get_lang()
    orig_emoji = rich_mod._runtime_custom_emoji_enabled
    yield
    translator.set_lang(orig_lang)
    translator.clear_cache()
    rich_mod._runtime_custom_emoji_enabled = orig_emoji


def _extract_rich_buttons(rich_msg: InputRichMessage):
    buttons = []
    for blk in rich_msg.blocks:
        if isinstance(blk, InputRichBlockTable):
            for row in blk.cells:
                for cell in row:
                    nodes = cell.text if isinstance(cell.text, list) else [cell.text]
                    for node in nodes:
                        if isinstance(node, RichTextButton):
                            buttons.append(node.button)
        elif isinstance(blk, InputRichBlockButtons):
            buttons.extend(blk.buttons)
    return buttons


def _extract_callbacks(rich_msg: InputRichMessage) -> list[str]:
    return [b.callback_data for b in _extract_rich_buttons(rich_msg) if b.callback_data]


def test_collect_ansible_playbooks_metadata_filtering_and_cb_encoding(tmp_path):
    (tmp_path / "update_servers.yml").write_text(
        "---\n"
        "- name: Update servers\n"
        "  hosts: all\n"
        "  tasks:\n"
        "    - name: Apt update\n"
        "      apt: update_cache=yes\n"
        "    - name: Apt upgrade\n"
        "      apt: upgrade=dist\n",
        encoding="utf-8",
    )
    (tmp_path / "docker_deploy.yaml").write_text(
        "---\n"
        "- name: Deploy containers\n"
        "  hosts:\n"
        "    - services\n"
        "    - vpn\n",
        encoding="utf-8",
    )
    (tmp_path / "broken.yml").write_text("::: [not valid yaml", encoding="utf-8")
    (tmp_path / "reboot_server.yml").write_text("- hosts: all\n", encoding="utf-8")
    (tmp_path / "_private.yml").write_text("- hosts: all\n", encoding="utf-8")

    long_cyr = "очень_длинное_имя_плейбука_для_проверки_лимита_телеграм.yml"
    (tmp_path / long_cyr).write_text("- name: Long\n  hosts: vps\n", encoding="utf-8")

    items = collect_ansible_playbooks(str(tmp_path))
    names = [p["filename"] for p in items]
    assert "reboot_server.yml" not in names
    assert "_private.yml" not in names
    assert names == sorted(["broken.yml", "docker_deploy.yaml", "update_servers.yml", long_cyr], key=str.lower)

    upd = next(p for p in items if p["filename"] == "update_servers.yml")
    assert upd["play_name"] == "Update servers"
    assert upd["hosts_expr"] == "all"
    assert upd["tasks_count"] == 2
    assert upd["callback_data"] == "ansible_run_update_servers.yml"

    dep = next(p for p in items if p["filename"] == "docker_deploy.yaml")
    assert dep["hosts_expr"] == "services, vpn"

    long_cb = encode_ansible_run_cb(long_cyr)
    assert len(long_cb.encode("utf-8")) <= 64
    all_files = [str(tmp_path / n) for n in names]
    resolved = resolve_ansible_playbook_file(long_cb.removeprefix("ansible_run_"), all_files)
    assert resolved == str(tmp_path / long_cyr)


def test_ansible_main_rich_dashboard_ru_en_pagination_and_empty(tmp_path):
    rich_mod._runtime_custom_emoji_enabled = True
    playbooks = [
        {
            "filename": "update_servers.yml",
            "clean_name": "update_servers.yml",
            "callback_data": "ansible_run_update_servers.yml",
            "play_name": "Update servers",
            "hosts_expr": "all",
            "tasks_count": 4,
        },
        {
            "filename": "setup_docker.yaml",
            "clean_name": "setup_docker.yaml",
            "callback_data": "ansible_run_setup_docker.yaml",
            "play_name": "",
            "hosts_expr": "services",
            "tasks_count": 2,
        },
    ]

    for lang in ("ru", "en"):
        translator.set_lang(lang)
        translator.clear_cache()

        msg = build_ansible_main_rich_message(
            playbooks,
            dir_exists=True,
            playbooks_dir=str(tmp_path),
            hosts_count=5,
            groups_count=2,
            use_custom_emoji=True,
        )
        assert isinstance(msg, InputRichMessage)
        assert isinstance(msg.blocks[0], InputRichBlockButtons)  # breadcrumbs
        assert isinstance(msg.blocks[1], InputRichBlockSectionHeading)
        tables = [b for b in msg.blocks if isinstance(b, InputRichBlockTable)]
        assert len(tables) == 2  # inventory summary + playbooks table
        assert len(tables[0].cells) == 1
        assert len(tables[1].cells) == 3  # header + 2 playbooks
        assert isinstance(msg.blocks[-1], InputRichBlockFooter)

        cbs = {b.callback_data: b for b in _extract_rich_buttons(msg) if b.callback_data}
        assert "main_menu" in cbs
        assert "ansible_main" in cbs
        assert cbs["ansible_setup_env"].callback_data == "ansible_setup_env"
        assert cbs["ansible_run_update_servers.yml"].style == "link"
        assert cbs["ansible_run_setup_docker.yaml"].style == "link"

        stripped = strip_custom_emojis_from_rich_message(msg)
        stripped_btns = _extract_rich_buttons(stripped)
        for btn in stripped_btns:
            txt = str(btn.text)
            assert not txt.startswith("🔒 🔑")

    # Pagination when > 8 playbooks
    many = [
        {
            "filename": f"pb_{i:02d}.yml",
            "clean_name": f"pb_{i:02d}.yml",
            "callback_data": f"ansible_run_pb_{i:02d}.yml",
            "play_name": f"Play {i:02d}",
            "hosts_expr": "all",
            "tasks_count": 1,
        }
        for i in range(10)
    ]
    msg_p1 = build_ansible_main_rich_message(many, page=1, page_size=8)
    tables_p1 = [b for b in msg_p1.blocks if isinstance(b, InputRichBlockTable)]
    assert len(tables_p1[1].cells) == 3  # header + 2 remaining on page 1
    assert "ansible_pb_page:0" in _extract_callbacks(msg_p1)

    # Empty & missing dir states
    msg_empty = build_ansible_main_rich_message([], dir_exists=True, playbooks_dir=str(tmp_path))
    assert len([b for b in msg_empty.blocks if isinstance(b, InputRichBlockTable)]) == 1  # only inventory bar
    assert any(isinstance(b, InputRichBlockParagraph) for b in msg_empty.blocks)

    msg_missing = build_ansible_main_rich_message([], dir_exists=False, playbooks_dir="/missing/ansible")
    assert not any(isinstance(b, InputRichBlockTable) for b in msg_missing.blocks)
    assert any(isinstance(b, InputRichBlockParagraph) for b in msg_missing.blocks)


def test_ansible_setup_rich_dashboard_ru_en():
    rich_mod._runtime_custom_emoji_enabled = True
    host_results = [
        (SimpleNamespace(host="10.0.0.10:8006", display_name="PVE-Main"), True),
        (SimpleNamespace(host="10.0.0.20:8006", display_name="PVE-Router"), False),
    ]
    lxc_results = [
        ({"host_id": "pve1", "host_label": "PVE-Main", "vmid": 102, "name": "sentinel-panel"}, True),
    ]
    vps_results = [
        ({"label": "VPS-DE", "ip": "198.51.100.50"}, False),
    ]

    for lang in ("ru", "en"):
        translator.set_lang(lang)
        translator.clear_cache()

        msg = build_ansible_setup_rich_message(
            host_results=host_results,
            lxc_results=lxc_results,
            vps_results=vps_results,
            multi_pve=True,
            fallback_pve_ip="127.0.0.1",
            use_custom_emoji=True,
        )
        assert isinstance(msg, InputRichMessage)
        tables = [b for b in msg.blocks if isinstance(b, InputRichBlockTable)]
        assert len(tables) == 1
        assert len(tables[0].cells) == 5  # header + 2 PVE + 1 LXC + 1 VPS
        assert isinstance(msg.blocks[-1], InputRichBlockFooter)

        cbs = _extract_callbacks(msg)
        for expected in (
            "main_menu",
            "ansible_main",
            "ansible_setup_host",
            "ansible_setup_lxc",
            "ansible_setup_vps",
            "ansible_setup_env",
        ):
            assert expected in cbs

        stripped = strip_custom_emojis_from_rich_message(msg)
        for btn in _extract_rich_buttons(stripped):
            assert not str(btn.text).startswith("📦 📦")


@pytest.mark.asyncio
async def test_ansible_main_and_setup_handlers_rich_and_fallback(tmp_path):
    translator.set_lang("ru")
    translator.clear_cache()

    (tmp_path / "update_servers.yml").write_text("- name: Update\n  hosts: all\n", encoding="utf-8")
    long_cyr = "длинный_плейбук_с_кириллицей_для_проверки_хэш_токена_и_лимита_64_байта.yml"
    (tmp_path / long_cyr).write_text("- name: Long\n  hosts: all\n", encoding="utf-8")
    (tmp_path / "hosts.ini").write_text("[vpn]\nvps1 ansible_host=198.51.100.10\n", encoding="utf-8")

    storage = MemoryStorage()
    state = FSMContext(storage=storage, key=StorageKey(bot_id=1, chat_id=501, user_id=501))

    def _make_cb(data: str, *, with_doc: bool = False):
        cb = MagicMock(spec=CallbackQuery)
        cb.data = data
        cb.answer = AsyncMock()
        msg = MagicMock()
        msg.chat.id = 501
        msg.message_id = 88
        msg.document = MagicMock() if with_doc else None
        msg.photo = None
        msg.video = None
        msg.delete = AsyncMock()
        msg.edit_text = AsyncMock()
        msg.answer = AsyncMock()
        cb.message = msg
        return cb

    mock_edit_rich = AsyncMock()
    mock_send_rich = AsyncMock()

    with settings.override(ansible_playbooks_dir=str(tmp_path)), \
         patch("modules.ansible.handlers.playbooks.generate_ansible_hosts_ini", return_value=True), \
         patch("modules.ansible.keyboards.generate_ansible_hosts_ini", return_value=True), \
         patch("modules.ansible.handlers.playbooks.edit_rich_message", mock_edit_rich), \
         patch("modules.ansible.handlers.playbooks.send_rich_message", mock_send_rich):

        # 1. ansible_main -> Rich dashboard via edit_rich_message
        await process_ansible_main(_make_cb("ansible_main"), state)
        mock_edit_rich.assert_awaited_once()
        main_rich = mock_edit_rich.call_args.args[2]
        assert isinstance(main_rich, InputRichMessage)
        assert "ansible_run_update_servers.yml" in _extract_callbacks(main_rich)

        # 2. Returning to ansible_main from document message -> deletes doc and calls send_rich_message
        cb_doc = _make_cb("ansible_main", with_doc=True)
        await process_ansible_main(cb_doc, state)
        cb_doc.message.delete.assert_awaited_once()
        mock_send_rich.assert_awaited_once()
        assert isinstance(mock_send_rich.call_args.args[1], InputRichMessage)

        # 3. Pagination handler
        mock_edit_rich.reset_mock()
        await process_ansible_pb_page(_make_cb("ansible_pb_page:0"), state)
        mock_edit_rich.assert_awaited_once()

        # 4. Clicking hashed playbook callback resolves real file in ask_for_host
        mock_edit_rich.reset_mock()
        hashed_cb = encode_ansible_run_cb(long_cyr)
        await ask_for_host(_make_cb(hashed_cb), state)
        assert (await state.get_data())["real_filename"] == long_cyr
        assert await state.get_state() == AnsibleState.waiting_for_host.state

    # 5. Fallback to InlineKeyboardMarkup when edit_rich_message fails
    cb_fb = _make_cb("ansible_main")
    with settings.override(ansible_playbooks_dir=str(tmp_path)), \
         patch("modules.ansible.handlers.playbooks.generate_ansible_hosts_ini", return_value=True), \
         patch("modules.ansible.keyboards.generate_ansible_hosts_ini", return_value=True), \
         patch("modules.ansible.handlers.playbooks.edit_rich_message", AsyncMock(side_effect=RuntimeError("Rich unsupported"))):
        await process_ansible_main(cb_fb, state)
    cb_fb.message.edit_text.assert_awaited_once()
    assert isinstance(cb_fb.message.edit_text.call_args.kwargs["reply_markup"], InlineKeyboardMarkup)

    # 6. Setup menu sends Rich readiness table
    cb_setup = _make_cb("ansible_setup_env")
    mock_setup_edit = AsyncMock()
    with settings.override(ansible_playbooks_dir=str(tmp_path)), \
         patch("modules.ansible.handlers.setup.check_and_generate_ansible_keys"), \
         patch("modules.ansible.handlers.setup.read_ansible_pubkey", return_value=("ssh-ed25519 AAAA", None)), \
         patch("modules.ansible.handlers.setup.fetch_running_lxc_resources", AsyncMock(return_value=[])), \
         patch("modules.ansible.handlers.setup.check_host_ansible_status", AsyncMock(return_value=True)), \
         patch("modules.ansible.handlers.setup.edit_rich_message", mock_setup_edit):
        await process_ansible_setup_menu(cb_setup)

    mock_setup_edit.assert_awaited_once()
    setup_rich = mock_setup_edit.call_args.kwargs["text"]
    assert isinstance(setup_rich, InputRichMessage)
    assert "ansible_setup_host" in _extract_callbacks(setup_rich)
