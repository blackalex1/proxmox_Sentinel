"""Sing-box & Xray-core Proxy Engine Manager for Sentinel Controller."""

from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
import sys
from typing import Optional, Tuple

from ..core.common import (
    BOLD,
    CYAN,
    GREEN,
    RED,
    RESET,
    YELLOW,
    call_bin_core_ffi,
    log_banner,
    log_error,
    log_info,
    log_success,
    get_platform_info,
)
from ..core.downloader import Downloader


class ProxyEngineManager:
    """Manages version detection, downloading and updating Sing-box and Xray-core directly via sentinel-core."""

    def __init__(
        self,
        bin_dir: str,
        proxy_url: Optional[str] = None,
        auto_mode: bool = False,
    ) -> None:
        self.bin_dir = bin_dir
        self.proxy_url = proxy_url
        self.auto_mode = auto_mode
        self.downloader = Downloader(proxy_url=proxy_url)

        os.makedirs(self.bin_dir, exist_ok=True)

    def _get_platform_info(self) -> Tuple[str, str, str]:
        """Detects OS, Arch for singbox, and Arch for xray."""
        info = get_platform_info()
        return info["os_name"], info["arch"], info["arch_xray"]

    def _find_sentinel_core_bin(self) -> Optional[str]:
        """Finds sentinel-core CLI binary in bin_dir or system PATH."""
        os_name, arch_sb, _ = self._get_platform_info()
        exe_ext = ".exe" if os_name == "windows" else ""
        candidates = [
            os.path.join(self.bin_dir, f"sentinel-core-{os_name}-{arch_sb}{exe_ext}"),
            os.path.join(self.bin_dir, f"sentinel-core{exe_ext}"),
        ]
        for cand in candidates:
            if os.path.isfile(cand):
                if os_name != "windows":
                    try:
                        # nosemgrep: python.lang.security.audit.insecure-file-permissions.insecure-file-permissions
                        os.chmod(cand, 0o755)
                    except Exception:
                        pass
                return cand
        return shutil.which("sentinel-core") or shutil.which(f"sentinel-core{exe_ext}")

    def _run_sentinel_cli(self, args: list[str], timeout: float = 180.0) -> Optional[dict]:
        """Executes sentinel-core CLI command directly and returns parsed JSON dict."""
        sc_bin = self._find_sentinel_core_bin()
        if not sc_bin:
            log_error(f"Бинарник sentinel-core не найден в {self.bin_dir}.")
            return None

        cmd = [sc_bin] + args
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
            out = (proc.stdout or "").strip()
            if proc.returncode != 0:
                err_msg = (proc.stderr or out or f"exit code {proc.returncode}").strip()
                log_error(f"Ошибка sentinel-core ({args[0]}): {err_msg}")
                return None
            if out:
                try:
                    data = json.loads(out)
                    if isinstance(data, dict):
                        return data
                except json.JSONDecodeError:
                    pass
            return {"success": True}
        except Exception as e:
            log_error(f"Не удалось выполнить sentinel-core {' '.join(args[:2])}: {e}")
            return None

    def get_installed_versions(self) -> Tuple[Optional[str], Optional[str]]:
        """Returns installed versions: (singbox_version, xray_version)."""
        sb_ver = None
        xray_ver = None

        sb_bin = os.path.join(self.bin_dir, "sing-box.exe" if platform.system() == "Windows" else "sing-box")
        if os.path.isfile(sb_bin):
            if platform.system() != "Windows":
                try:
                    # nosemgrep: python.lang.security.audit.insecure-file-permissions.insecure-file-permissions
                    os.chmod(sb_bin, 0o755)
                except Exception:
                    pass
            try:
                out = subprocess.check_output([sb_bin, "version"], stderr=subprocess.STDOUT, timeout=3).decode()
                m = re.search(r"sing-box version\s+([v\d\.\-]+)", out, re.IGNORECASE)
                if m:
                    sb_ver = m.group(1)
                else:
                    first_line = out.strip().split("\n")[0]
                    sb_ver = first_line.split()[2] if len(first_line.split()) > 2 else "установлен"
            except Exception:
                sb_ver = "установлен"

        xray_bin = os.path.join(self.bin_dir, "xray.exe" if platform.system() == "Windows" else "xray")
        if os.path.isfile(xray_bin):
            if platform.system() != "Windows":
                try:
                    # nosemgrep: python.lang.security.audit.insecure-file-permissions.insecure-file-permissions
                    os.chmod(xray_bin, 0o755)
                except Exception:
                    pass
            try:
                out = subprocess.check_output([xray_bin, "version"], stderr=subprocess.STDOUT, timeout=3).decode()
                m = re.search(r"Xray\s+([v\d\.\-]+)", out, re.IGNORECASE)
                if m:
                    xray_ver = m.group(1)
                else:
                    first_line = out.strip().split("\n")[0]
                    xray_ver = first_line.split()[1] if len(first_line.split()) > 1 else "установлен"
            except Exception:
                xray_ver = "установлен"

        return sb_ver, xray_ver

    _REPO_TO_TARGET = {
        "SagerNet/sing-box": "sing-box",
        "XTLS/Xray-core": "xray",
        "apernet/hysteria": "hysteria2",
    }
    _TARGET_TO_REPO = {
        "sing-box": "SagerNet/sing-box",
        "xray": "XTLS/Xray-core",
        "hysteria2": "HyNetworks/hysteria",
    }

    def fetch_latest_release(self, repo: str) -> Optional[str]:
        """Queries sentinel-core C-FFI first, falling back to GitHub API for latest release tag."""
        target = self._REPO_TO_TARGET.get(repo)
        if target:
            ffi_res = call_bin_core_ffi(
                self.bin_dir,
                "SentinelListReleases",
                {
                    "target": target,
                    "channel": "stable",
                    "limit": 5,
                    "proxyUrl": self.proxy_url or "",
                },
            )
            if isinstance(ffi_res, dict) and ffi_res.get("success"):
                releases = ffi_res.get("releases") or []
                if isinstance(releases, list):
                    for rel in releases:
                        if isinstance(rel, dict) and not (rel.get("prerelease") or rel.get("is_prerelease")):
                            tag = rel.get("tag") or rel.get("tag_name")
                            if tag:
                                return str(tag)
                    if releases and isinstance(releases[0], dict):
                        tag = releases[0].get("tag") or releases[0].get("tag_name")
                        if tag:
                            return str(tag)

        data = self.downloader.fetch_github_api(f"https://api.github.com/repos/{repo}/releases/latest")
        if isinstance(data, dict):
            tag = data.get("tag_name")
            if tag:
                return tag
        return None

    @staticmethod
    def _normalize_sha256(raw: Optional[str]) -> str:
        s = str(raw or "").strip()
        if s.lower().startswith("sha256:"):
            s = s[7:].strip()
        return s.lower() if re.fullmatch(r"[0-9a-fA-F]{64}", s) else ""

    def _expected_asset_name(self, target: str, tag: str) -> str:
        os_name, arch_sb, _ = self._get_platform_info()
        clean_tag = tag.lstrip("vV")
        if target == "sing-box" and clean_tag:
            ext = ".zip" if os_name == "windows" else ".tar.gz"
            return f"sing-box-{clean_tag}-{os_name}-{arch_sb}{ext}"
        if target == "hysteria2":
            hy_arch = "arm" if arch_sb == "armv7" else arch_sb
            exe_ext = ".exe" if os_name == "windows" else ""
            return f"hysteria-{os_name}-{hy_arch}{exe_ext}"
        return ""

    def _resolve_release_download_and_sha(
        self, target: str, tag: Optional[str] = None
    ) -> Tuple[Optional[str], Optional[str], Optional[str]]:
        """Resolves (tag, download_url, sha256) using mirrored GitHub API / expanded_assets HTML."""
        repo = self._TARGET_TO_REPO.get(target)
        if not repo:
            return tag, None, None

        norm_tag = tag if (not tag or tag.startswith(("v", "V"))) else f"v{tag}"
        if target == "hysteria2" and norm_tag and not norm_tag.startswith("app/"):
            api_tag = f"app/{norm_tag}"
        else:
            api_tag = norm_tag

        endpoint = (
            f"https://api.github.com/repos/{repo}/releases/tags/{api_tag}"
            if api_tag
            else f"https://api.github.com/repos/{repo}/releases/latest"
        )
        data = self.downloader.fetch_github_api(endpoint, timeout=8.0)
        resolved_tag = norm_tag
        dl_url: Optional[str] = None
        sha_hex = ""

        if isinstance(data, dict):
            raw_tag = str(data.get("tag_name") or "").strip()
            if raw_tag:
                resolved_tag = raw_tag[4:] if raw_tag.startswith("app/") else raw_tag
            expected_name = self._expected_asset_name(target, resolved_tag or "")
            for asset in data.get("assets") or []:
                if not isinstance(asset, dict):
                    continue
                name = str(asset.get("name") or "")
                if expected_name and name.lower() == expected_name.lower():
                    dl_url = str(asset.get("browser_download_url") or "") or None
                    sha_hex = self._normalize_sha256(asset.get("digest"))
                    break

        if not sha_hex and resolved_tag:
            expected_name = self._expected_asset_name(target, resolved_tag)
            web_tag = f"app/{resolved_tag}" if target == "hysteria2" else resolved_tag
            if expected_name:
                raw_html = self.downloader.download_bytes_with_mirrors(
                    f"https://github.com/{repo}/releases/expanded_assets/{web_tag}",
                    label_for_log=f"{target} expanded_assets",
                )
                if raw_html:
                    html = raw_html.decode("utf-8", errors="ignore")
                    pat_clip = re.compile(
                        rf'<clipboard-copy\b[^>]*?{re.escape(expected_name)}[^>]*?\bvalue="sha256:([0-9a-fA-F]{{64}})"',
                        re.IGNORECASE | re.DOTALL,
                    )
                    m = pat_clip.search(html)
                    if not m:
                        pat_near = re.compile(
                            rf"{re.escape(expected_name)}.{{0,1200}}?\bsha256:([0-9a-fA-F]{{64}})\b",
                            re.IGNORECASE | re.DOTALL,
                        )
                        m = pat_near.search(html)
                    if m:
                        sha_hex = m.group(1).lower()
                if not dl_url:
                    dl_url = f"https://github.com/{repo}/releases/download/{web_tag}/{expected_name}"

        return resolved_tag or tag, dl_url, sha_hex or None

    def _download_artifact(self, target: str, display_name: str, tag: Optional[str] = None) -> bool:
        """Downloads and verifies an engine binary directly via sentinel-core artifacts-download."""
        log_info(f"Загрузка {BOLD}{display_name}{RESET} напрямую через sentinel-core (SHA-256)...")
        args = ["artifacts-download", "--target", target, "--bin-dir", self.bin_dir, "--force"]
        norm_tag = ""
        if tag:
            norm_tag = tag if tag.startswith(("v", "V")) else f"v{tag}"
            args.extend(["--version", norm_tag])
        if self.proxy_url:
            args.extend(["--proxy", self.proxy_url])

        res = self._run_sentinel_cli(args)
        if (not res or not res.get("success", True)) and target in ("sing-box", "hysteria2"):
            r_tag, dl_url, sha_hex = self._resolve_release_download_and_sha(target, norm_tag or None)
            if sha_hex:
                log_info(f"Повторная загрузка {BOLD}{display_name}{RESET} с SHA-256 из зеркал GitHub...")
                payload = {
                    "target": target,
                    "binDir": self.bin_dir,
                    "force": True,
                    "sha256": sha_hex,
                }
                if r_tag:
                    payload["version"] = r_tag
                if dl_url:
                    payload["downloadUrl"] = dl_url
                if self.proxy_url:
                    payload["proxyUrl"] = self.proxy_url
                res = self._run_sentinel_cli(["artifacts-download", "--json", json.dumps(payload)])

        if not res or not res.get("success", True):
            log_error(f"Не удалось загрузить {display_name} через sentinel-core")
            return False

        bin_name = f"{target}.exe" if platform.system() == "Windows" else target
        target_bin = os.path.join(self.bin_dir, bin_name)
        if os.path.isfile(target_bin) and os.path.getsize(target_bin) > 0:
            if platform.system() != "Windows":
                try:
                    # nosemgrep: python.lang.security.audit.insecure-file-permissions.insecure-file-permissions
                    os.chmod(target_bin, 0o755)
                except Exception:
                    pass
            log_success(f"{display_name} установлен -> {target_bin}")
            return True

        log_error(f"Файл {target_bin} отсутствует после загрузки {display_name}")
        return False

    def download_singbox(self, tag: Optional[str] = None) -> bool:
        """Downloads and installs Sing-box binary directly via sentinel-core."""
        return self._download_artifact("sing-box", "Sing-box", tag=tag)

    def download_xray(self, tag: Optional[str] = None) -> bool:
        """Downloads and installs Xray-core and geo files directly via sentinel-core."""
        ok = self._download_artifact("xray", "Xray-core", tag=tag)
        if ok:
            self.download_geo()
        return ok

    def download_geo(self) -> bool:
        """Downloads geoip.dat and geosite.dat directly via sentinel-core C-FFI or CLI fallback."""
        ffi_res = call_bin_core_ffi(
            self.bin_dir,
            "SentinelDownloadGeoFiles",
            {"binDir": self.bin_dir, "proxyUrl": self.proxy_url or ""},
        )
        if isinstance(ffi_res, dict) and ffi_res.get("success"):
            return True

        args = ["geo-download", "--bin-dir", self.bin_dir]
        if self.proxy_url:
            args.extend(["--proxy", self.proxy_url])
        res = self._run_sentinel_cli(args)
        return bool(res and res.get("success", True))

    def manage_engines(self) -> None:
        """Interactive or automated menu for managing Sing-box and Xray-core proxy engines."""
        sb_cur, xray_cur = self.get_installed_versions()

        if not sys.stdin.isatty() or self.auto_mode:
            if not sb_cur:
                log_info("Sing-box не обнаружен. Автоматическая загрузка через sentinel-core...")
                self.download_singbox()
            return

        sb_latest = self.fetch_latest_release("SagerNet/sing-box")
        xray_latest = self.fetch_latest_release("XTLS/Xray-core")

        log_banner("🚀 PROXY / VPN ДВИЖКИ", "Установка и обновление Sing-box / Xray-core")
        sb_disp = f"{GREEN}{sb_cur}{RESET}" if sb_cur else f"{RED}Не установлен{RESET}"
        xray_disp = f"{GREEN}{xray_cur}{RESET}" if xray_cur else f"{RED}Не установлен{RESET}"

        print(f"  • Sing-box:  {sb_disp} (GitHub: {CYAN}{sb_latest or '—'}{RESET})")
        print(f"  • Xray-core: {xray_disp} (GitHub: {CYAN}{xray_latest or '—'}{RESET})\n")

        is_sb_installed = bool(sb_cur)
        default_choice = "4" if is_sb_installed else "1"

        if not is_sb_installed:
            print(f"  {CYAN}1){RESET} 🟢 Установить Sing-box [Рекомендуется / По умолчанию]")
            print(f"  {CYAN}2){RESET} 🟢 Установить Xray-core")
            print(f"  {CYAN}3){RESET} 🌐 Установить оба движка (Sing-box + Xray-core)")
            print(f"  {CYAN}4){RESET} ⏹️  Пропустить установку движков\n")
        else:
            print(f"  {CYAN}1){RESET} 🔄 Обновить / переустановить Sing-box")
            print(f"  {CYAN}2){RESET} 🔄 Обновить / переустановить Xray-core")
            print(f"  {CYAN}3){RESET} 🌐 Обновить оба движка")
            print(f"  {CYAN}4){RESET} ⏹️  Оставить текущие версии [По умолчанию / Пропустить]\n")

        while True:
            try:
                raw = input(f"  {BOLD}Выберите вариант [1-4]{RESET} (по умолчанию {default_choice}): ").strip()
            except (EOFError, KeyboardInterrupt):
                print("")
                raw = default_choice
            choice = re.sub(r"[^1-4]", "", raw) or default_choice

            if choice == "1":
                self.download_singbox(sb_latest)
                break
            elif choice == "2":
                self.download_xray(xray_latest)
                break
            elif choice == "3":
                self.download_singbox(sb_latest)
                self.download_xray(xray_latest)
                break
            elif choice == "4":
                log_info("Обновление прокси-движков пропущено.")
                break
