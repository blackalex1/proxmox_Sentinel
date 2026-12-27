import json
import os
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

CONTROLLER_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if CONTROLLER_ROOT not in sys.path:
    sys.path.insert(0, CONTROLLER_ROOT)

from core.config import settings
from core.env_utils import (
    atomic_write_json,
    atomic_write_text,
    echo_lang,
    modify_env_list_value,
    read_env_file,
    set_env_value,
)
from core.sender import safe_edit_text


def test_atomic_write_text_and_json_no_leftover_tmp(tmp_path):
    txt_file = tmp_path / "sample.txt"
    atomic_write_text(str(txt_file), "привет\nмир\n", mode=0o600)
    assert txt_file.read_text(encoding="utf-8") == "привет\nмир\n"

    json_file = tmp_path / "sample.json"
    atomic_write_json(str(json_file), {"node": "альфа", "items": [1, 2]}, indent=2)
    assert json.loads(json_file.read_text(encoding="utf-8")) == {"node": "альфа", "items": [1, 2]}

    with pytest.raises(TypeError):
        atomic_write_json(str(json_file), {"bad": object()})

    leftover_tmp = [p.name for p in tmp_path.iterdir() if ".tmp." in p.name]
    assert leftover_tmp == []


def test_set_env_value_create_if_missing_and_modify_list(tmp_path):
    env_file = tmp_path / ".env"

    assert set_env_value(str(env_file), "NEW_VAR", "val1") is False
    assert set_env_value(str(env_file), "NEW_VAR", "val1", create_if_missing=True) is True
    assert read_env_file(str(env_file)) == {"NEW_VAR": "val1"}

    ok, action = modify_env_list_value(str(env_file), "TRUSTED_ADMIN_IPS", "10.0.0.1")
    assert ok is True
    assert action == "appended"

    ok, action = modify_env_list_value(str(env_file), "TRUSTED_ADMIN_IPS", "10.0.0.2")
    assert ok is True
    assert action == "added_item"
    assert read_env_file(str(env_file))["TRUSTED_ADMIN_IPS"] == "10.0.0.1,10.0.0.2"

    ok, action = modify_env_list_value(str(env_file), "TRUSTED_ADMIN_IPS", "10.0.0.1", remove=True)
    assert ok is True
    assert action == "removed_item"
    assert read_env_file(str(env_file))["TRUSTED_ADMIN_IPS"] == "10.0.0.2"

    ok, action = modify_env_list_value(str(env_file), "TRUSTED_ADMIN_IPS", "10.0.0.2", remove=True)
    assert ok is True
    assert action == "cleared"
    assert read_env_file(str(env_file))["TRUSTED_ADMIN_IPS"] == ""


def test_prompt_variable_and_utils_modify_env_value(tmp_path, monkeypatch):
    import core.env_verifier as env_verifier
    from setup_modules.utils import modify_env_value

    env_file = tmp_path / ".env"
    env_file.write_text("PROXMOX_HOST=192.168.1.50:8006\n", encoding="utf-8")

    monkeypatch.setattr(env_verifier, "env_path", str(env_file))
    with patch("builtins.input", return_value="10.20.30.40:8006"):
        chosen = env_verifier.prompt_variable("PROXMOX_HOST", "Proxmox host")
    assert chosen == "10.20.30.40:8006"
    assert read_env_file(str(env_file))["PROXMOX_HOST"] == "10.20.30.40:8006"

    assert modify_env_value(str(env_file), "TRUSTED_ADMIN_IPS", "1.2.3.4", remove=False) is True
    assert read_env_file(str(env_file))["TRUSTED_ADMIN_IPS"] == "1.2.3.4"
    assert modify_env_value(str(tmp_path / "missing.env"), "FOO", "bar") is False


def test_echo_lang_switches_with_settings():
    with settings.override(bot_language="ru"):
        assert echo_lang("рус", "eng") == "рус"
    with settings.override(bot_language="en"):
        assert echo_lang("рус", "eng") == "eng"


def test_proxmox_resolve_lxc_display_name(monkeypatch):
    from modules.proxmox.api import ProxmoxManager

    mgr = ProxmoxManager()
    monkeypatch.setattr(mgr, "sync_clients", lambda: None)
    mgr._clients = {
        "local": SimpleNamespace(host_id="local", display_name="PVE1", is_local=True),
        "pve2": SimpleNamespace(host_id="pve2", display_name="PVE2", is_local=False),
    }
    cache = {101: "vpn-local", ("pve2", 202): "[PVE2] web-edge"}

    assert mgr.resolve_lxc_display_name("local", 101, name_cache=cache) == "vpn-local"
    assert mgr.resolve_lxc_display_name("local", 101, include_host_prefix=True, name_cache=cache) == "[PVE1] vpn-local"
    assert mgr.resolve_lxc_display_name("pve2", 202, include_host_prefix=True, name_cache=cache) == "[PVE2] web-edge"
    assert mgr.resolve_lxc_display_name("pve2", 202, strip_host_prefix=True, name_cache=cache) == "web-edge"
    assert mgr.resolve_lxc_display_name("pve2", 999, default="Unknown", name_cache=cache) == "Unknown"


@pytest.mark.asyncio
async def test_safe_edit_text_variants():
    msg = MagicMock()
    msg.edit_text = AsyncMock(return_value=True)
    msg.delete = AsyncMock()
    replacement = MagicMock()
    msg.answer = AsyncMock(return_value=replacement)

    res_msg, changed = await safe_edit_text(msg, "<b>ok</b>")
    assert res_msg is msg
    assert changed is True

    msg.edit_text = AsyncMock(side_effect=RuntimeError("Bad Request: message is not modified"))
    res_msg, changed = await safe_edit_text(msg, "<b>same</b>")
    assert res_msg is msg
    assert changed is False

    msg.edit_text = AsyncMock(side_effect=RuntimeError("Bad Request: there is no text in the message to edit"))
    res_msg, changed = await safe_edit_text(msg, "<b>photo caption</b>", recreate_on_no_text=True)
    msg.delete.assert_awaited_once()
    msg.answer.assert_awaited_once()
    assert res_msg is replacement
    assert changed is True

    msg.edit_text = AsyncMock(side_effect=RuntimeError("Bad Request: chat not found"))
    with pytest.raises(RuntimeError, match="chat not found"):
        await safe_edit_text(msg, "<b>err</b>", recreate_on_no_text=True)

    msg.edit_text = AsyncMock(return_value=True)
    res_msg, changed = await safe_edit_text(msg, "<b>kw</b>", reply_markup=None, text_as_kwarg=True)
    assert res_msg is msg
    assert changed is True
    assert msg.edit_text.call_args.kwargs["text"] == "<b>kw</b>"
    assert msg.edit_text.call_args.kwargs["reply_markup"] is None


@pytest.mark.asyncio
async def test_run_local_cmd_success_and_timeout():
    import asyncio
    from core.sys_utils import run_local_cmd

    mock_proc = MagicMock()
    mock_proc.communicate = AsyncMock(return_value=(b"  hello \n", b""))
    mock_proc.returncode = 0
    mock_proc.kill = MagicMock()
    mock_proc.wait = AsyncMock()

    with patch("asyncio.create_subprocess_exec", AsyncMock(return_value=mock_proc)) as mock_exec:
        rc, out_s, err_s, timed_out = await run_local_cmd(["echo", "hello"], strip=True)
    assert (rc, out_s, err_s, timed_out) == (0, "hello", "", False)
    mock_exec.assert_called_once()

    mock_proc_timeout = MagicMock()
    mock_proc_timeout.returncode = None
    mock_proc_timeout.kill = MagicMock()
    mock_proc_timeout.wait = AsyncMock()

    async def slow_comm():
        await asyncio.sleep(0.2)
        return b"", b""

    mock_proc_timeout.communicate = slow_comm
    with patch("asyncio.create_subprocess_exec", AsyncMock(return_value=mock_proc_timeout)):
        rc, out_s, err_s, timed_out = await run_local_cmd(["sleep", "5"], timeout=0.01)
    assert (rc, out_s, err_s, timed_out) == (-1, "", "", True)
    mock_proc_timeout.kill.assert_called_once()


@pytest.mark.asyncio
async def test_config_html_bridge_and_spectre_toggle_helpers():
    from core import sentinel_core_bridge
    from core.config import Settings
    from core.spectre_client.manager import SpectreClientManager
    from core.telegram_html import clean_html_for_telegram, clean_mixed_html_to_markdown

    assert Settings._parse_spectre_panels_json('[{"name": "p1"}, "skip"]') == [{"name": "p1"}]
    assert Settings._parse_proxmox_hosts_json("not-json") == []

    sample_html = "<table><tr><th>A</th><th>B</th></tr><tr><td>IP</td><td>1.2.3.4</td></tr></table>"
    assert "IP | 1.2.3.4" in clean_mixed_html_to_markdown(sample_html)
    assert "IP: 1.2.3.4" in clean_html_for_telegram(sample_html)

    with patch.object(sentinel_core_bridge, "_ffi_call_json", return_value={"success": True, "saved": 7}):
        assert sentinel_core_bridge.rotator_refresh_cache("cache.json") == 7
    with patch.object(sentinel_core_bridge, "_ffi_call_json", side_effect=RuntimeError("no ffi")):
        res = sentinel_core_bridge.download_geo_files("bin")
        assert res["success"] is False

    mgr = SpectreClientManager()
    fake_panel = MagicMock()
    fake_panel.name = "node-1"
    fake_panel.request = AsyncMock(return_value=(True, {"success": True, "msg": "done"}))
    mgr._panels = {"p1": fake_panel}
    assert await mgr.disable_client_everywhere("u@test") == [("node-1", True, "done")]
    assert fake_panel.request.call_args.args[:2] == ("POST", "/api/security/disable-client")
    assert await mgr.enable_client_everywhere("u@test") == [("node-1", True, "done")]
    assert fake_panel.request.call_args.args[:2] == ("POST", "/api/security/enable-client")


def test_updater_common_helpers():
    from updater.controller.engines import ProxyEngineManager
    from updater.core.common import (
        get_platform_info,
        reload_enable_restart_systemd,
        sync_git_and_bootstrap_self,
    )
    from updater.core.sentinel_core import SentinelCoreManager

    info = get_platform_info()
    assert SentinelCoreManager(bin_dir=".")._get_platform_info() == (
        info["os_name"],
        info["arch"],
        info["lib_ext"],
    )
    assert ProxyEngineManager(bin_dir=".")._get_platform_info() == (
        info["os_name"],
        info["arch"],
        info["arch_xray"],
    )

    with patch("updater.core.common.run_command", return_value=SimpleNamespace(returncode=0)) as mock_run:
        assert reload_enable_restart_systemd("proxmox-lxc-bot") is True
        assert mock_run.call_count == 3

    git_mgr = MagicMock()
    sync_git_and_bootstrap_self(git_mgr, ".", skip_git=True, bootstrapped=False)
    git_mgr.display_changelog.assert_called_once_with(max_commits=3)


@pytest.mark.asyncio
async def test_spectre_and_router_styled_keyboards_and_pagination():
    from handlers.spectre.panel import cb_spectre_clients, render_spectre_client_view
    from handlers.ban_center import render_ban_center
    from modules.router import handlers as router_handlers
    from core.spectre_client import spectre_manager

    fake_panel = MagicMock()
    fake_panel.name = "node-alpha"
    fake_panel.url = "https://panel.local:8443"
    fake_panel.secret_path = "sec"

    clients_payload = [{"email": f"user{i:02d}@test.com", "enable": 1 if i % 2 == 0 else 0} for i in range(18)]

    async def fake_request(method, path, **kwargs):
        if path == "/api/security/search-client":
            key = (kwargs.get("params") or {}).get("key", "")
            if key:
                return True, {"success": True, "clients": [clients_payload[0]]}
            return True, {"success": True, "clients": clients_payload}
        if path == "/panel/api/clients/onlines":
            return True, {"success": True, "obj": ["user00@test.com"]}
        return True, {}

    fake_panel.request = AsyncMock(side_effect=fake_request)
    orig_panels = dict(spectre_manager._panels)
    spectre_manager._panels = {"p1": fake_panel}
    try:
        cb = MagicMock()
        cb.data = "spectre_clients:p1:1"
        cb.message = MagicMock()
        cb.message.edit_text = AsyncMock()
        cb.answer = AsyncMock()

        await cb_spectre_clients(cb)
        markup = cb.message.edit_text.call_args.kwargs["reply_markup"]
        # 8 client rows + 1 pagination row + 1 back row = 10 rows
        assert len(markup.inline_keyboard) == 10
        pag_row = markup.inline_keyboard[8]
        assert [b.callback_data for b in pag_row] == [
            "spectre_clients:p1:0",
            None,
            "spectre_clients:p1:2",
        ]
        assert pag_row[1].text == "2/3"

        from core.rich import InputRichBlockButtons, InputRichMessage

        with patch("core.sender.edit_rich_message", new_callable=AsyncMock) as mock_rich_edit:
            ok, err = await render_spectre_client_view(123, 456, "p1", "user00@test.com")
        assert (ok, err) == (True, None)
        rich_msg = mock_rich_edit.call_args.kwargs["text"]
        assert isinstance(rich_msg, InputRichMessage)
        rich_styles = [
            btn.style
            for blk in rich_msg.blocks
            if isinstance(blk, InputRichBlockButtons)
            for btn in blk.buttons
        ]
        assert "primary" in rich_styles and "danger" in rich_styles

        with patch("core.sender.edit_rich_message", new_callable=AsyncMock, side_effect=[RuntimeError("rich off"), None]) as mock_fb_edit:
            ok_fb, err_fb = await render_spectre_client_view(123, 456, "p1", "user00@test.com")
        assert (ok_fb, err_fb) == (True, None)
        client_kb = mock_fb_edit.call_args_list[1].kwargs["reply_markup"]
        styles = [btn.style for row in client_kb.inline_keyboard for btn in row]
        assert "primary" in styles and "danger" in styles
    finally:
        spectre_manager._panels = orig_panels

    with (
        patch.object(router_handlers, "get_router_clients", AsyncMock(return_value=[{"ip": "10.0.0.5", "hostname": "phone", "mac": "aa:bb", "active": True}])),
        patch.object(router_handlers, "execute_read_one", AsyncMock(return_value=None)),
        patch.object(router_handlers, "execute_read_all", AsyncMock(return_value=[])),
        patch.object(router_handlers, "get_router_allowed_ports", AsyncMock(return_value=[])),
    ):
        _, r_kb = await router_handlers.render_client_details("10.0.0.5")
    r_styles = [btn.style for row in r_kb.inline_keyboard for btn in row]
    assert "danger" in r_styles and "success" in r_styles

    async def _fake_read_all(query, *args, **kwargs):
        if "temp_bans" in query:
            return [{"server_ip": "local", "dst_ip": "1.2.3.4", "expire_time": "2099-01-01T00:00:00", "reason": "scan"}]
        return []

    with (
        patch("handlers.ban_center.execute_read_all", side_effect=_fake_read_all),
        patch("handlers.ban_center.execute_write", AsyncMock()),
        patch("core.db.get_state", AsyncMock(return_value=None)),
        patch("core.spectre_client.spectre_manager.iter_panel_items", return_value=[]),
    ):
        _, bc_kb = await render_ban_center(None)
    assert any(btn.style == "success" for row in bc_kb.inline_keyboard for btn in row)


def test_bridge_and_updater_ffi_first_helpers(tmp_path):
    import ctypes
    from core import sentinel_core_bridge
    from updater.controller.engines import ProxyEngineManager
    from updater.core.common import call_bin_core_ffi, find_sentinel_core_shared_lib, get_platform_info
    from updater.core.sentinel_core import SentinelCoreManager

    with patch.object(sentinel_core_bridge, "_ffi_call_json", return_value={"success": True, "releases": [{"tag": "v2.0.0"}]}) as mock_ffi:
        rel_res = sentinel_core_bridge.list_releases("xray", channel="beta", include_prerelease=True, limit=10, proxy_url="socks5://127.0.0.1:1080")
        assert rel_res["success"] is True
        assert mock_ffi.call_args.args[0] == "SentinelListReleases"
        assert json.loads(mock_ffi.call_args.args[1])["includePrerelease"] is True

    with patch.object(sentinel_core_bridge, "_ffi_call_json", return_value={"success": True, "has_update": True, "latest_version": "v2.0.1"}) as mock_ffi:
        chk_res = sentinel_core_bridge.check_release_update("sentinel-core", "v2.0.0", channel="stable")
        assert chk_res["has_update"] is True
        assert mock_ffi.call_args.args[0] == "SentinelCheckReleaseUpdate"
        assert json.loads(mock_ffi.call_args.args[1])["currentVersion"] == "v2.0.0"

    with patch.object(sentinel_core_bridge, "_ffi_call_json", side_effect=RuntimeError("boom")):
        assert sentinel_core_bridge.list_releases("xray")["releases"] == []
        assert sentinel_core_bridge.check_release_update("xray")["success"] is False

    # Empty bin_dir has no shared library -> returns None safely
    assert find_sentinel_core_shared_lib(str(tmp_path)) is None
    assert call_bin_core_ffi(str(tmp_path), "SentinelListReleases", {"target": "xray"}) is None

    # Create a platform-matching shared library stub in tmp_path
    pinfo = get_platform_info()
    lib_file = tmp_path / f"libsentinel-core-{pinfo['os_name']}-{pinfo['arch']}{pinfo['lib_ext']}"
    lib_file.write_bytes(b"stub")
    assert find_sentinel_core_shared_lib(str(tmp_path)) == str(lib_file)

    fake_lib = MagicMock()
    fake_lib.SentinelFreeString = MagicMock()
    fake_lib.SentinelListReleases = MagicMock(return_value=99999)
    fake_lib.SentinelDownloadGeoFiles = MagicMock(return_value=88888)

    c_ptr_responses = {
        99999: json.dumps({
            "success": True,
            "releases": [
                {"tag": "v1.9.0-beta.1", "prerelease": True},
                {"tag": "v1.8.5", "prerelease": False},
            ],
        }).encode("utf-8"),
        88888: json.dumps({"success": True}).encode("utf-8"),
    }

    def fake_cast(ptr_arg, _target_type):
        val = getattr(ptr_arg, "value", ptr_arg)
        return SimpleNamespace(value=c_ptr_responses[val])

    eng_mgr = ProxyEngineManager(bin_dir=str(tmp_path), proxy_url="socks5://127.0.0.1:10808")
    core_mgr = SentinelCoreManager(bin_dir=str(tmp_path), proxy_url="socks5://127.0.0.1:10808")

    with (
        patch.object(ctypes, "CDLL", return_value=fake_lib),
        patch.object(ctypes, "cast", side_effect=fake_cast),
        patch.object(eng_mgr.downloader, "fetch_github_api", side_effect=AssertionError("HTTP API fallback should not run when FFI succeeds")),
        patch.object(core_mgr.downloader, "fetch_github_api", side_effect=AssertionError("HTTP API fallback should not run when FFI succeeds")),
        patch("subprocess.run", side_effect=AssertionError("subprocess fallback should not run when FFI succeeds")),
    ):
        assert eng_mgr.fetch_latest_release("SagerNet/sing-box") == "v1.8.5"
        assert eng_mgr.download_geo() is True
        assert core_mgr.fetch_releases() == ("v1.8.5", "v1.9.0-beta.1", "v1.9.0-beta.1")

    assert fake_lib.SentinelFreeString.call_count == 3
    fake_lib.SentinelFreeString.assert_any_call(99999)
    fake_lib.SentinelFreeString.assert_any_call(88888)

    # Verify clean fallback when FFI fails
    fake_lib_err = MagicMock()
    fake_lib_err.SentinelListReleases = MagicMock(return_value=b'{"success": false, "error": "net"}')
    with (
        patch.object(ctypes, "CDLL", return_value=fake_lib_err),
        patch.object(eng_mgr.downloader, "fetch_github_api", return_value={"tag_name": "v1.8.4"}),
    ):
        assert eng_mgr.fetch_latest_release("SagerNet/sing-box") == "v1.8.4"
