"""Common utilities: ANSI formatting, modern box styling, process runner, and system checks."""

from __future__ import annotations

import ctypes
import json
import os
import platform
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
import unicodedata
from typing import Any, Callable, Dict, List, Optional

# ANSI Colors & Styles
RESET = "\033[0m"
BOLD = "\033[1m"
DIM = "\033[2m"
ITALIC = "\033[3m"
UNDERLINE = "\033[4m"

# Standard Colors
RED = "\033[38;5;196m"
GREEN = "\033[38;5;46m"
YELLOW = "\033[38;5;226m"
BLUE = "\033[38;5;39m"
MAGENTA = "\033[38;5;201m"
CYAN = "\033[38;5;51m"
WHITE = "\033[38;5;231m"
GRAY = "\033[38;5;245m"
DARK_GRAY = "\033[38;5;238m"

ANSI_REGEX = re.compile(r"\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])")


def get_display_width(text: str) -> int:
    """Calculates visible terminal column display width accurately, handling emojis and East Asian characters."""
    clean = ANSI_REGEX.sub("", text)
    width = 0
    for char in clean:
        if char == "\ufe0f":
            continue
        eaw = unicodedata.east_asian_width(char)
        if eaw in ("W", "F"):
            width += 2
        elif 0x1F300 <= ord(char) <= 0x1FAFF:
            width += 2
        elif unicodedata.category(char) in ("Mn", "Me", "Cf"):
            continue
        else:
            width += 1
    return width


def pad_center(text: str, total_width: int) -> str:
    """Centers text accurately based on visible terminal column width."""
    d_width = get_display_width(text)
    if d_width >= total_width:
        return text
    total_padding = total_width - d_width
    left_padding = total_padding // 2
    right_padding = total_padding - left_padding
    return f"{' ' * left_padding}{text}{' ' * right_padding}"


def log_info(msg: str) -> None:
    """Informative status message."""
    print(f"  {BLUE}ℹ{RESET} {msg}", flush=True)


def log_success(msg: str) -> None:
    """Success status message."""
    print(f"  {GREEN}✔{RESET} {msg}", flush=True)


def log_warn(msg: str) -> None:
    """Warning status message."""
    print(f"  {YELLOW}⚠{RESET} {msg}", flush=True)


def log_error(msg: str) -> None:
    """Error status message."""
    print(f"  {RED}✖{RESET} {msg}", flush=True)


def log_step(step_num: int, total_steps: int, title: str) -> None:
    """Renders a visually appealing step header."""
    badge = f"{CYAN}[{step_num}/{total_steps}]{RESET}"
    print(f"\n{badge} {BOLD}{WHITE}{title}{RESET}")
    print(f"  {DARK_GRAY}{'─' * 50}{RESET}")


def log_banner(title: str, subtitle: Optional[str] = None) -> None:
    """Renders a modern boxed banner with pixel-perfect right border alignment."""
    t_clean = title.replace("\ufe0f", "")
    s_clean = (subtitle or "").replace("\ufe0f", "") if subtitle else None

    t_width = get_display_width(t_clean)
    s_width = get_display_width(s_clean or "") if s_clean else 0
    content_width = max(t_width, s_width) + 6
    total_width = max(content_width, 58)
    inner_width = total_width - 4

    border_top = f"╭{'─' * (total_width - 2)}╮"
    border_bot = f"╰{'─' * (total_width - 2)}╯"

    print(f"\n{CYAN}{border_top}{RESET}")
    print(f"{CYAN}│{RESET} {BOLD}{WHITE}{pad_center(t_clean, inner_width)}{RESET} {CYAN}│{RESET}")
    if s_clean:
        print(f"{CYAN}│{RESET} {DIM}{pad_center(s_clean, inner_width)}{RESET} {CYAN}│{RESET}")
    print(f"{CYAN}{border_bot}{RESET}\n", flush=True)


class ProgressBar:
    """Modern inline download progress bar with live speed, percentage, ETA, and spinner."""

    SPINNER_FRAMES = ["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"]

    def __init__(self, filename: str, total_bytes: int = 0) -> None:
        self.filename = filename
        self.total_bytes = total_bytes
        self.downloaded_bytes = 0
        self.start_time = time.time()
        self.last_update_time = self.start_time
        self.last_bytes = 0
        self.current_speed = 0.0
        self.frame_idx = 0
        self.bar_width = 24
        self.is_tty = sys.stdout.isatty()

    def update(self, chunk_size: int) -> None:
        """Updates downloaded bytes and renders progress."""
        self.downloaded_bytes += chunk_size
        now = time.time()
        dt = now - self.last_update_time

        if dt >= 0.08 or (self.total_bytes > 0 and self.downloaded_bytes >= self.total_bytes):
            db = self.downloaded_bytes - self.last_bytes
            if dt > 0:
                self.current_speed = 0.7 * self.current_speed + 0.3 * (db / dt)
            self.last_update_time = now
            self.last_bytes = self.downloaded_bytes
            self.render()

    def render(self) -> None:
        """Renders live single-line progress bar."""
        if not self.is_tty:
            return

        spinner = self.SPINNER_FRAMES[self.frame_idx % len(self.SPINNER_FRAMES)]
        self.frame_idx += 1

        elapsed = max(0.001, time.time() - self.start_time)
        avg_speed = self.downloaded_bytes / elapsed
        speed = self.current_speed if self.current_speed > 0 else avg_speed

        if speed >= 1024 * 1024:
            speed_str = f"{speed / (1024 * 1024):.1f} MB/s"
        else:
            speed_str = f"{speed / 1024:.1f} KB/s"

        cur_mb = self.downloaded_bytes / (1024 * 1024)

        if self.total_bytes > 0:
            pct = min(100.0, (self.downloaded_bytes / self.total_bytes) * 100.0)
            filled = int(self.bar_width * (pct / 100.0))
            bar = "█" * filled + "░" * (self.bar_width - filled)
            tot_mb = self.total_bytes / (1024 * 1024)

            remaining_bytes = max(0, self.total_bytes - self.downloaded_bytes)
            eta_sec = int(remaining_bytes / speed) if speed > 0 else 0
            eta_str = f"{eta_sec}s" if eta_sec < 60 else f"{eta_sec // 60}m {eta_sec % 60}s"

            line = (
                f"\r  {CYAN}{spinner}{RESET} "
                f"[{GREEN}{bar}{RESET}] "
                f"{BOLD}{pct:5.1f}%{RESET} "
                f"({cur_mb:4.1f}/{tot_mb:4.1f} MB) • "
                f"{YELLOW}{speed_str:>9}{RESET} • "
                f"ETA {DARK_GRAY}{eta_str:<4}{RESET}"
            )
        else:
            line = (
                f"\r  {CYAN}{spinner}{RESET} "
                f"Загрузка: {BOLD}{cur_mb:4.1f} MB{RESET} • "
                f"{YELLOW}{speed_str:>9}{RESET}"
            )

        sys.stdout.write(line)
        sys.stdout.flush()

    def finish(self, success: bool = True) -> None:
        """Clears progress line and outputs final completion message."""
        if self.is_tty:
            sys.stdout.write("\r" + " " * 95 + "\r")
            sys.stdout.flush()

        if success:
            elapsed = max(0.001, time.time() - self.start_time)
            avg_speed = self.downloaded_bytes / elapsed
            speed_str = f"{avg_speed / (1024 * 1024):.1f} MB/s" if avg_speed >= 1024 * 1024 else f"{avg_speed / 1024:.1f} KB/s"
            size_mb = self.downloaded_bytes / (1024 * 1024)
            log_success(f"Загружено: {BOLD}{self.filename}{RESET} ({size_mb:.2f} MB) [{YELLOW}{speed_str}{RESET}]")


def check_root() -> None:
    """Verifies that the script is executed with root/sudo privileges on Linux/Unix systems."""
    if platform.system() != "Windows":
        if os.geteuid() != 0:
            log_error("Для обновления требуются права root (sudo).")
            print(f"\n  {YELLOW}Пожалуйста, запустите:{RESET} {BOLD}sudo ./update.sh{RESET}\n")
            sys.exit(1)


def ensure_unencrypted_dns() -> None:
    """Configures fallback DNS resolution on Linux/Unix systems if needed."""
    if platform.system() == "Windows":
        return
    try:
        socket.gethostbyname("github.com")
    except Exception:
        try:
            with open("/etc/resolv.conf", "a") as f:
                f.write("\nnameserver 1.1.1.1\nnameserver 8.8.8.8\n")
        except Exception:
            pass


def free_port(port: int) -> None:
    """Kills any stale process binding to the specified TCP port."""
    if platform.system() == "Windows":
        return

    try:
        if shutil.which("fuser"):
            subprocess.run(["fuser", "-k", "-9", f"{port}/tcp"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        pass

    try:
        if shutil.which("lsof"):
            out = subprocess.check_output(["lsof", "-t", f"-i:{port}"], stderr=subprocess.DEVNULL).decode().strip()
            for pid_str in out.split():
                if pid_str.isdigit():
                    try:
                        os.kill(int(pid_str), signal.SIGKILL)
                    except Exception:
                        pass
    except Exception:
        pass

    try:
        subprocess.run(["pkill", "-9", "-f", "_failover_"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        subprocess.run(["pkill", "-9", "-f", "singbox_failover"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        subprocess.run(["pkill", "-9", "-f", "xray_failover"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        pass


def run_command(
    cmd: List[str],
    cwd: Optional[str] = None,
    env: Optional[Dict[str, str]] = None,
    check: bool = True,
    capture: bool = False,
    timeout: Optional[float] = None,
) -> subprocess.CompletedProcess:
    """Runs system command without a shell."""
    if isinstance(cmd, str):
        raise ValueError("run_command requires an argument list, not a shell string.")
    merged_env = os.environ.copy()
    if env:
        merged_env.update(env)

    return subprocess.run(
        cmd,
        cwd=cwd,
        env=merged_env,
        shell=False,
        check=check,
        capture_output=capture,
        text=True,
        timeout=timeout,
    )


def get_platform_info() -> Dict[str, str]:
    """Detects normalized OS name, CPU architecture, Xray arch alias, and library extension."""
    system = platform.system().lower()
    machine = platform.machine().lower()

    os_name = "linux"
    if "darwin" in system:
        os_name = "darwin"
    elif "windows" in system:
        os_name = "windows"

    arch = "amd64"
    arch_xray = "64"
    if "aarch64" in machine or "arm64" in machine:
        arch = "arm64"
        arch_xray = "arm64-v8a"
    elif "armv7" in machine or "armhf" in machine or "arm" in machine:
        arch = "armv7"
        arch_xray = "arm32-v7a"
    elif "x86_64" in machine or "amd64" in machine:
        arch = "amd64"
        arch_xray = "64"

    lib_ext = ".so"
    if os_name == "windows":
        lib_ext = ".dll"
    elif os_name == "darwin":
        lib_ext = ".dylib"

    return {
        "os_name": os_name,
        "arch": arch,
        "arch_xray": arch_xray,
        "lib_ext": lib_ext,
    }


def install_interrupt_handler(cleanup_fn: Callable[[], Any]) -> None:
    """Installs SIGINT/SIGTERM cleanup handlers that exit cleanly with status 130."""
    def _cleanup_signal(signum, frame):
        print(f"\n  {YELLOW}Прерывание процесса. Очистка ресурсов...{RESET}")
        cleanup_fn()
        sys.exit(130)

    signal.signal(signal.SIGINT, _cleanup_signal)
    signal.signal(signal.SIGTERM, _cleanup_signal)


def log_git_head_revision(project_dir: str, label: str) -> None:
    """Displays short Git HEAD revision when available."""
    try:
        head_proc = subprocess.run(
            ["git", "-c", "safe.directory=*", "rev-parse", "--short", "HEAD"],
            cwd=project_dir,
            capture_output=True,
            text=True,
        )
        if head_proc.returncode == 0 and head_proc.stdout.strip():
            print(f"  📌 {label}: {BOLD}{head_proc.stdout.strip()}{RESET}\n")
    except Exception:
        pass


def sync_git_and_bootstrap_self(
    git_mgr: Any,
    project_dir: str,
    *,
    skip_git: bool,
    bootstrapped: bool,
    post_update_message: str = "Кодовая база приложения обновлена. Продолжение процесса...",
) -> None:
    """Syncs repository via git_mgr and re-execs updater if update.sh or updater/ changed."""
    old_head_env = os.getenv("SENTINEL_OLD_HEAD")
    new_head_env = os.getenv("SENTINEL_NEW_HEAD")

    if old_head_env and new_head_env and old_head_env != new_head_env:
        log_success(f"Кодовая база обновлена: {BOLD}{old_head_env[:7]} → {new_head_env[:7]}{RESET}")
        git_mgr.display_changelog(from_commit=old_head_env, to_commit=new_head_env)
        return

    if not skip_git and not bootstrapped:
        updated = git_mgr.update_codebase(silent_if_uptodate=False)
        if updated:
            old_c = git_mgr.last_old_commit
            new_c = git_mgr.last_new_commit
            if old_c:
                os.environ["SENTINEL_OLD_HEAD"] = old_c
            if new_c:
                os.environ["SENTINEL_NEW_HEAD"] = new_c

            updater_diff = ""
            if old_c and new_c and old_c != new_c:
                updater_diff = run_command(
                    ["git", "-c", "safe.directory=*", "diff", "--name-only", f"{old_c}..{new_c}", "--", "update.sh", "updater/"],
                    cwd=project_dir,
                    capture=True,
                    check=False,
                ).stdout.strip()

            if updater_diff:
                log_info("Обнаружены изменения в самом скрипте обновления. Перезапуск...")
                os.environ["BOOTSTRAPPED"] = "1"
                pass_args = [a for a in sys.argv[1:] if a not in ("--bootstrapped", "")]
                update_sh = os.path.join(project_dir, "update.sh")
                bash_bin = shutil.which("bash") or "/bin/bash"

                if os.path.isfile(update_sh) and shutil.which("bash") and sys.platform != "win32":
                    os.execv(bash_bin, ["bash", update_sh, "--bootstrapped"] + pass_args)
                else:
                    new_argv = [sys.executable, "-m", "updater.main", "--bootstrapped"] + pass_args
                    os.execv(sys.executable, new_argv)
            else:
                log_success(post_update_message)
            return

    log_success("Кодовая база актуальна (Up to date).")
    git_mgr.display_changelog(max_commits=3)


def reload_enable_restart_systemd(service_name: str, *, warn_on_error: bool = False) -> bool:
    """Runs daemon-reload, enable, and restart for a systemd service unit."""
    try:
        run_command(["systemctl", "daemon-reload"], check=False, timeout=10.0)
        run_command(["systemctl", "enable", service_name], check=False, timeout=10.0)
        res = run_command(["systemctl", "restart", service_name], check=False, timeout=25.0)
        if res.returncode == 0:
            log_success(f"Служба {BOLD}{service_name}.service{RESET} успешно перезапущена!")
            return True
        msg = f"Не удалось перезапустить {service_name}.service (код {res.returncode})"
        if warn_on_error:
            log_warn(msg)
        else:
            log_error(msg)
        return False
    except Exception as e:
        msg = f"Ошибка управления службой {service_name}: {e}"
        if warn_on_error:
            log_warn(msg)
        else:
            log_error(msg)
        return False


def find_sentinel_core_shared_lib(bin_dir: str) -> Optional[str]:
    """Locates libsentinel-core shared library inside bin_dir if present."""
    if not bin_dir or not os.path.isdir(bin_dir):
        return None
    info = get_platform_info()
    os_name = info["os_name"]
    arch = info["arch"]
    lib_ext = info["lib_ext"]
    candidates = [
        os.path.join(bin_dir, f"libsentinel-core-{os_name}-{arch}{lib_ext}"),
        os.path.join(bin_dir, f"libsentinel-core{lib_ext}"),
        os.path.join(bin_dir, "libsentinel-core.so"),
    ]
    for cand in dict.fromkeys(candidates):
        if os.path.isfile(cand):
            return cand
    return None


def call_bin_core_ffi(
    bin_dir: str,
    func_name: str,
    payload: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    """Calls a JSON-based sentinel-core C-FFI export inside bin_dir and frees returned C strings."""
    lib_path = find_sentinel_core_shared_lib(bin_dir)
    if not lib_path:
        return None
    ptr: Any = None
    lib: Any = None
    try:
        lib = ctypes.CDLL(lib_path)
        fn = getattr(lib, func_name, None)
        if fn is None:
            return None
        free_fn = getattr(lib, "SentinelFreeString", None)
        if free_fn is not None:
            free_fn.argtypes = [ctypes.c_void_p]
            free_fn.restype = None

        if payload is not None:
            fn.argtypes = [ctypes.c_char_p]
            fn.restype = ctypes.c_void_p
            ptr = fn(json.dumps(payload).encode("utf-8"))
        else:
            fn.argtypes = []
            fn.restype = ctypes.c_void_p
            ptr = fn()

        if not ptr:
            return None
        if isinstance(ptr, (bytes, bytearray)):
            raw_str = bytes(ptr).decode("utf-8", errors="replace")
        elif isinstance(ptr, str):
            raw_str = ptr
        else:
            raw_bytes = ctypes.cast(ctypes.c_void_p(ptr), ctypes.c_char_p).value
            if not raw_bytes:
                return None
            raw_str = raw_bytes.decode("utf-8", errors="replace")
        parsed = json.loads(raw_str)
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None
    finally:
        if ptr and isinstance(ptr, int) and lib is not None:
            free_fn = getattr(lib, "SentinelFreeString", None)
            if free_fn is not None:
                try:
                    free_fn(ptr)
                except Exception:
                    pass


_TMP_ARTIFACT_RE = re.compile(r"\.tmp\.([^/\\]+)$")


def _is_process_alive(pid: int) -> bool:
    """Checks whether a local process ID is still running."""
    if pid <= 0:
        return False
    if pid == os.getpid():
        return True
    if os.name == "nt":
        try:
            process_query_limited = 0x1000
            still_active = 259
            handle = ctypes.windll.kernel32.OpenProcess(process_query_limited, False, pid)
            if not handle:
                return ctypes.GetLastError() == 5
            try:
                exit_code = ctypes.c_uint(0)
                if ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                    return exit_code.value == still_active
                return True
            finally:
                ctypes.windll.kernel32.CloseHandle(handle)
        except Exception:
            return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except Exception:
        return False


def cleanup_stale_bin_temp_files(bin_dir: str, max_age_sec: float = 60.0) -> int:
    """Removes orphaned updater *.tmp.* download artifacts inside bin_dir."""
    if not bin_dir or not os.path.isdir(bin_dir):
        return 0
    removed = 0
    now = time.time()
    try:
        entries = list(os.scandir(bin_dir))
    except OSError:
        return 0

    for entry in entries:
        match = _TMP_ARTIFACT_RE.search(entry.name)
        if not match:
            continue
        try:
            if not entry.is_file(follow_symlinks=False):
                continue
            stat_res = entry.stat(follow_symlinks=False)
        except OSError:
            continue

        suffix = match.group(1)
        pid = int(suffix) if suffix.isdigit() else 0
        if pid > 0 and _is_process_alive(pid):
            continue

        eff_min_age = max_age_sec if pid > 0 else (max(max_age_sec, 600.0) if max_age_sec > 0 else 0.0)
        if eff_min_age > 0 and (now - stat_res.st_mtime) < eff_min_age:
            continue

        try:
            os.remove(entry.path)
            removed += 1
        except OSError:
            pass
    return removed
