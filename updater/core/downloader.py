"""Direct GitHub and Multi-Mirror Downloader with live ProgressBar and SHA-256 validation."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
import os
import platform
import shutil
import subprocess
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from .common import (
    BOLD,
    CYAN,
    DARK_GRAY,
    DIM,
    GREEN,
    RED,
    RESET,
    WHITE,
    YELLOW,
    ProgressBar,
    log_error,
    log_info,
    log_success,
    log_warn,
)

USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"

# High-speed CDN mirror prefixes (ordered by baseline reliability)
FAST_MIRRORS = [
    "https://gh-proxy.com/",
    "https://ghfast.top/",
    "https://gh.ddlc.top/",
    "https://ghproxy.net/",
]

_PROBE_SAMPLE_BYTES = 262144        # 256 KB для быстрого замера пропускной способности источника
_PROBE_MIN_FAST_BPS = 51200         # 50 KB/s минимальный порог «быстрого» источника при пробе
_LARGE_ASSET_THRESHOLD = 512 * 1024 # 512 KB (мелкие файлы не тратят время на параллельный зонд)
_ROUTE_DEMOTE_TTL_SEC = 180.0

_ROUTE_STATE_LOCK = threading.Lock()
_PREFERRED_DOWNLOAD_ROUTES: Dict[str, List[Tuple[bool, str]]] = {}
_DEMOTED_DOWNLOAD_ROUTES: Dict[Tuple[str, bool, str], float] = {}
_PREFERRED_API_ROUTES: Dict[str, List[Tuple[bool, str]]] = {}
_DEMOTED_API_ROUTES: Dict[Tuple[str, bool, str], float] = {}


def clear_downloader_route_cache() -> None:
    """Сбрасывает межфайловый кэш предпочтительных и деградировавших зеркал (для тестов)."""
    with _ROUTE_STATE_LOCK:
        _PREFERRED_DOWNLOAD_ROUTES.clear()
        _DEMOTED_DOWNLOAD_ROUTES.clear()
        _PREFERRED_API_ROUTES.clear()
        _DEMOTED_API_ROUTES.clear()


class Downloader:
    """Handles resilient file downloads with real-time ProgressBar, HTTP API requests, and SHA-256 validation."""

    def __init__(self, proxy_url: Optional[str] = None, progress_callback: Optional[Any] = None) -> None:
        self.proxy_url = proxy_url
        self.progress_callback = progress_callback

    @staticmethod
    def _proxy_cache_key(proxy_url: Optional[str]) -> str:
        return str(proxy_url or "").strip()

    @staticmethod
    def _format_curl_proxy(proxy_url: str) -> str:
        p = str(proxy_url or "").strip()
        if p.startswith("socks5://"):
            return "socks5h://" + p[len("socks5://"):]
        return p

    @staticmethod
    def _source_label(use_proxy: bool, prefix: str = "") -> str:
        if prefix:
            host = prefix.split("://", 1)[-1].strip("/")
            return f"зеркало {host}"
        return "прокси" if use_proxy else "GitHub"

    def _build_base_routes(self, base_url: str) -> List[Tuple[str, bool, str, str]]:
        """Возвращает базовый список кандидатов `(full_url, use_proxy, prefix, label)`."""
        clean_url = base_url
        for mirror in FAST_MIRRORS:
            if clean_url.startswith(mirror):
                clean_url = clean_url[len(mirror):]
                break

        raw_routes: List[Tuple[bool, str]] = []
        if self.proxy_url:
            raw_routes.append((True, ""))
            for prefix in FAST_MIRRORS:
                raw_routes.append((False, prefix))
            raw_routes.append((False, ""))
        else:
            raw_routes.append((False, ""))
            for prefix in FAST_MIRRORS:
                raw_routes.append((False, prefix))

        result: List[Tuple[str, bool, str, str]] = []
        for use_proxy, prefix in raw_routes:
            full_url = f"{prefix}{clean_url}" if prefix else clean_url
            result.append((full_url, use_proxy, prefix, self._source_label(use_proxy, prefix)))
        return result

    def _order_routes(
        self,
        routes: List[Tuple[str, bool, str, str]],
        preferred_map: Dict[str, List[Tuple[bool, str]]],
        demoted_map: Dict[Tuple[str, bool, str], float],
    ) -> List[Tuple[str, bool, str, str]]:
        """Упорядочивает маршруты: сначала кэшированные быстрые, затем свежие, в конце — недавно затормозившие."""
        pkey = self._proxy_cache_key(self.proxy_url)
        now = time.monotonic()
        with _ROUTE_STATE_LOCK:
            expired = [k for k, exp in demoted_map.items() if exp < now]
            for k in expired:
                demoted_map.pop(k, None)
            preferred = list(preferred_map.get(pkey, ()))
            demoted_set = {
                (u_p, pfx)
                for (k_proxy, u_p, pfx), exp in demoted_map.items()
                if k_proxy == pkey and exp >= now
            }

        rank_pref = {rk: idx for idx, rk in enumerate(preferred)}
        return sorted(
            routes,
            key=lambda item: (
                1 if (item[1], item[2]) in demoted_set else 0,
                0 if (item[1], item[2]) in rank_pref else 1,
                rank_pref.get((item[1], item[2]), 0),
            ),
        )

    def _has_promoted_route(self, routes: List[Tuple[str, bool, str, str]]) -> bool:
        pkey = self._proxy_cache_key(self.proxy_url)
        now = time.monotonic()
        with _ROUTE_STATE_LOCK:
            preferred = _PREFERRED_DOWNLOAD_ROUTES.get(pkey, [])
            if not preferred:
                return False
            route_keys = {(u_p, pfx) for _, u_p, pfx, _ in routes}
            for rk in preferred:
                if rk in route_keys and _DEMOTED_DOWNLOAD_ROUTES.get((pkey, rk[0], rk[1]), 0.0) < now:
                    return True
        return False

    def _mark_route_result(
        self,
        use_proxy: bool,
        prefix: str,
        *,
        success: bool,
        is_api: bool = False,
    ) -> None:
        pkey = self._proxy_cache_key(self.proxy_url)
        rk = (use_proxy, prefix)
        pref_map = _PREFERRED_API_ROUTES if is_api else _PREFERRED_DOWNLOAD_ROUTES
        dem_map = _DEMOTED_API_ROUTES if is_api else _DEMOTED_DOWNLOAD_ROUTES
        with _ROUTE_STATE_LOCK:
            if success:
                dem_map.pop((pkey, use_proxy, prefix), None)
                cur = [x for x in pref_map.get(pkey, []) if x != rk]
                cur.insert(0, rk)
                pref_map[pkey] = cur[:8]
            else:
                if pkey in pref_map:
                    pref_map[pkey] = [x for x in pref_map[pkey] if x != rk]
                dem_map[(pkey, use_proxy, prefix)] = time.monotonic() + _ROUTE_DEMOTE_TTL_SEC

    @staticmethod
    def _compute_progress_stats(downloaded: int, total: int, start_time: float, current_speed: float = 0.0) -> Tuple[int, str, str]:
        pct = int((downloaded / total) * 100) if total > 0 else 0
        elapsed = max(0.001, time.time() - start_time)
        speed = current_speed if current_speed > 0 else (downloaded / elapsed)
        if speed >= 1024 * 1024:
            speed_str = f"{speed / (1024 * 1024):.1f} MB/s"
        else:
            speed_str = f"{speed / 1024:.1f} KB/s"
        remaining = max(0, total - downloaded)
        eta_sec = int(remaining / speed) if speed > 0 and total > 0 else 0
        eta_str = f"{eta_sec}s" if eta_sec < 60 else f"{eta_sec // 60}m {eta_sec % 60}s"
        return pct, speed_str, eta_str

    def _query_content_length(self, url: str, use_proxy: bool) -> int:
        """Fetches Content-Length header by following redirects (-L)."""
        if shutil.which("curl"):
            try:
                cmd = ["curl", "-sIL", "--connect-timeout", "2", "--max-time", "3", "-H", f"User-Agent: {USER_AGENT}"]
                if use_proxy and self.proxy_url:
                    cmd.extend(["-x", self._format_curl_proxy(self.proxy_url)])
                else:
                    cmd.extend(["--noproxy", "*"])
                cmd.append(url)
                out = subprocess.check_output(cmd, stderr=subprocess.DEVNULL, timeout=3.5).decode("utf-8", errors="ignore")
                content_lengths = []
                for line in out.splitlines():
                    if line.lower().startswith("content-length:"):
                        val = line.split(":", 1)[1].strip()
                        if val.isdigit():
                            content_lengths.append(int(val))
                if content_lengths:
                    return content_lengths[-1]
            except Exception:
                pass
        return 0

    def _probe_route_speed(self, url: str, use_proxy: bool, timeout: float = 2.5) -> float:
        """Быстро замеряет реальную скорость загрузки первых ~256 КБ кандидата (байт/сек)."""
        if not shutil.which("curl"):
            return 0.0
        curl_cmd = [
            "curl", "-fsSL",
            "--connect-timeout", "2",
            "--max-time", str(timeout),
            "-r", f"0-{_PROBE_SAMPLE_BYTES - 1}",
            "-H", f"User-Agent: {USER_AGENT}",
        ]
        if use_proxy and self.proxy_url:
            curl_cmd.extend(["-x", self._format_curl_proxy(self.proxy_url)])
        else:
            curl_cmd.extend(["--noproxy", "*"])
        curl_cmd.append(url)

        proc = None
        started = time.monotonic()
        total_read = 0
        first_chunk = b""
        try:
            proc = subprocess.Popen(curl_cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            if proc.stdout:
                while total_read < _PROBE_SAMPLE_BYTES:
                    chunk = proc.stdout.read(32768)
                    if not chunk:
                        break
                    if not first_chunk:
                        first_chunk = chunk[:256]
                        head_lower = first_chunk.lstrip().lower()
                        if head_lower.startswith((b"<!doctype", b"<html", b'{"message":', b"404:")):
                            return 0.0
                    total_read += len(chunk)
                    if time.monotonic() - started >= timeout:
                        break
        except Exception:
            return 0.0
        finally:
            if proc is not None:
                try:
                    if proc.poll() is None:
                        proc.terminate()
                        try:
                            proc.wait(timeout=0.5)
                        except Exception:
                            proc.kill()
                except Exception:
                    pass

        if total_read <= 0:
            return 0.0
        elapsed = max(0.05, time.monotonic() - started)
        return float(total_read) / elapsed

    def _rank_routes_by_speed(
        self,
        routes: List[Tuple[str, bool, str, str]],
        log_name: str,
    ) -> List[Tuple[str, bool, str, str]]:
        """Быстро проверяет основной источник и при необходимости параллельно замеряет зеркала."""
        if len(routes) <= 1 or not shutil.which("curl"):
            return routes
        if self._has_promoted_route(routes):
            return routes

        log_info(f"Подбор самого быстрого источника для {BOLD}{log_name}{RESET}...")

        # Сначала быстро проверяем первый маршрут (прокси или прямой GitHub):
        # если он уже даёт >= 150 KB/s, не ждём 2-3с на заведомо медленных зеркалах.
        first_url, first_proxy, first_prefix, _ = routes[0]
        first_spd = self._probe_route_speed(first_url, first_proxy, timeout=2.0)
        if first_spd >= 153600:
            self._mark_route_result(first_proxy, first_prefix, success=True, is_api=False)
            return routes
        if first_spd > 0.0:
            self._mark_route_result(first_proxy, first_prefix, success=False, is_api=False)

        remaining_routes = routes[1:]
        speeds: Dict[Tuple[bool, str], float] = {(first_proxy, first_prefix): first_spd}
        try:
            with ThreadPoolExecutor(max_workers=min(6, len(remaining_routes))) as pool:
                fut_map = {
                    pool.submit(self._probe_route_speed, url, use_proxy): (url, use_proxy, prefix, label)
                    for url, use_proxy, prefix, label in remaining_routes
                }
                for fut in as_completed(fut_map, timeout=3.5):
                    _, use_proxy, prefix, _ = fut_map[fut]
                    try:
                        speeds[(use_proxy, prefix)] = float(fut.result() or 0.0)
                    except Exception:
                        speeds[(use_proxy, prefix)] = 0.0
        except Exception:
            pass

        if not speeds:
            return routes

        for (use_proxy, prefix), spd in speeds.items():
            if spd > 0.0 and spd < _PROBE_MIN_FAST_BPS:
                self._mark_route_result(use_proxy, prefix, success=False, is_api=False)

        fast_routes = [
            r for r in routes
            if speeds.get((r[1], r[2]), 0.0) >= _PROBE_MIN_FAST_BPS
        ]
        if fast_routes:
            fast_routes.sort(key=lambda r: speeds.get((r[1], r[2]), 0.0), reverse=True)
            best = fast_routes[0]
            self._mark_route_result(best[1], best[2], success=True, is_api=False)

        # Сначала быстрые по замеру (убывание скорости), потом остальные (включая непроверенные/медленные как fallback)
        ranked = sorted(
            routes,
            key=lambda r: (
                0 if speeds.get((r[1], r[2]), 0.0) >= _PROBE_MIN_FAST_BPS else 1,
                -speeds.get((r[1], r[2]), 0.0),
            ),
        )
        return ranked

    def _download_with_curl(
        self,
        url: str,
        dest: str,
        use_proxy: bool,
        filename_label: str,
        expected_size: int = 0,
        timeout: float = 30.0,
        progress_callback: Optional[Any] = None,
        has_fallback: bool = True,
        source_label: str = "",
    ) -> bool:
        """Executes curl with live ProgressBar updating as file chunks arrive on disk."""
        if not shutil.which("curl"):
            return False

        cb = progress_callback or self.progress_callback
        tmp_dest = f"{dest}.tmp.{os.getpid()}"
        if os.path.isfile(tmp_dest):
            try:
                os.remove(tmp_dest)
            except Exception:
                pass

        total_size = expected_size if expected_size > 0 else self._query_content_length(url, use_proxy)
        pbar = ProgressBar(filename=filename_label, total_bytes=total_size)

        is_large = (expected_size == 0 or expected_size >= _LARGE_ASSET_THRESHOLD) and not dest.endswith(".h")
        if has_fallback:
            connect_to = "3"
            speed_time = "3" if is_large else "4"
            speed_limit = "51200" if is_large else "10240"
            eff_timeout = int(timeout)
        else:
            connect_to = "5"
            speed_time = "10"
            speed_limit = "8192"
            eff_timeout = max(int(timeout), 90 if is_large else int(timeout))

        curl_cmd = [
            "curl", "-fsSL",
            "--connect-timeout", connect_to,
            "--max-time", str(eff_timeout),
            "--speed-time", speed_time,
            "--speed-limit", speed_limit,
            "-H", f"User-Agent: {USER_AGENT}",
            "-o", tmp_dest,
        ]

        if use_proxy and self.proxy_url:
            curl_cmd.extend(["-x", self._format_curl_proxy(self.proxy_url)])
        else:
            curl_cmd.extend(["--noproxy", "*"])

        curl_cmd.append(url)

        stalled_reason = ""
        succeeded = False
        try:
            proc = subprocess.Popen(curl_cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            last_size = 0
            attempt_started = time.monotonic()

            while proc.poll() is None:
                if os.path.isfile(tmp_dest):
                    cur_size = os.path.getsize(tmp_dest)
                    delta = cur_size - last_size
                    if delta > 0:
                        pbar.update(delta)
                        last_size = cur_size
                        if cb:
                            pct, spd, eta = self._compute_progress_stats(cur_size, total_size, pbar.start_time, pbar.current_speed)
                            try:
                                cb({
                                    "stage": f"Загрузка {filename_label}",
                                    "percent": pct,
                                    "downloaded_bytes": cur_size,
                                    "total_bytes": total_size,
                                    "speed": spd,
                                    "eta": eta,
                                    "filename": filename_label,
                                    "finished": False,
                                })
                            except Exception:
                                pass
                elapsed = time.monotonic() - attempt_started
                if (
                    has_fallback
                    and is_large
                    and elapsed >= 4.5
                    and last_size > 0
                    and (total_size == 0 or last_size < total_size * 0.85)
                ):
                    avg_bps = last_size / elapsed
                    if avg_bps < 40960:
                        stalled_reason = f"{avg_bps / 1024:.1f} KB/s"
                        try:
                            proc.terminate()
                            proc.wait(timeout=0.5)
                        except Exception:
                            try:
                                proc.kill()
                            except Exception:
                                pass
                        break
                time.sleep(0.06)

            if proc.returncode == 0 and not stalled_reason and os.path.isfile(tmp_dest):
                file_size = os.path.getsize(tmp_dest)
                delta = file_size - last_size
                if delta > 0:
                    pbar.update(delta)

                min_size = 2 * 1024 * 1024 if (dest.endswith(".so") or dest.endswith("sentinel-core") or dest.endswith(".dll")) else 100
                if file_size >= min_size:
                    if platform.system() != "Windows" and not dest.endswith(".h"):
                        try:
                            # nosemgrep: python.lang.security.audit.insecure-file-permissions.insecure-file-permissions
                            os.chmod(tmp_dest, 0o755)
                        except Exception:
                            pass
                    os.replace(tmp_dest, dest)
                    pbar.finish(success=True)
                    succeeded = True
                    if cb:
                        try:
                            cb({
                                "stage": f"Загрузка {filename_label} завершена",
                                "percent": 100,
                                "downloaded_bytes": file_size,
                                "total_bytes": total_size or file_size,
                                "speed": "",
                                "eta": "0s",
                                "filename": filename_label,
                                "finished": False,
                            })
                        except Exception:
                            pass
                    return True
        except Exception:
            pass
        finally:
            if not succeeded:
                pbar.finish(success=False)
                if stalled_reason and source_label:
                    log_warn(f"{source_label}: слишком медленно ({stalled_reason}), переключение на следующий источник...")
            if os.path.isfile(tmp_dest):
                try:
                    os.remove(tmp_dest)
                except Exception:
                    pass

        return False

    def download_file_with_mirrors(
        self,
        direct_url: str,
        dest_path: str,
        filename_for_log: str = "",
        expected_size: int = 0,
        progress_callback: Optional[Any] = None,
        probe_fastest: Optional[bool] = None,
    ) -> bool:
        """Downloads a file using cached fastest route / parallel speed race, then failover mirrors."""
        cb = progress_callback or self.progress_callback
        log_name = filename_for_log or os.path.basename(dest_path)
        log_info(f"Загрузка {BOLD}{log_name}{RESET}...")

        routes = self._order_routes(
            self._build_base_routes(direct_url),
            _PREFERRED_DOWNLOAD_ROUTES,
            _DEMOTED_DOWNLOAD_ROUTES,
        )

        should_probe = (
            (expected_size == 0 or expected_size >= _LARGE_ASSET_THRESHOLD) and not dest_path.endswith(".h")
            if probe_fastest is None
            else bool(probe_fastest)
        )
        if should_probe and len(routes) > 1:
            routes = self._rank_routes_by_speed(routes, log_name)

        total_routes = len(routes)
        for idx, (url, use_proxy, prefix, source_label) in enumerate(routes):
            has_fallback = idx < total_routes - 1
            if self._download_with_curl(
                url,
                dest_path,
                use_proxy=use_proxy,
                filename_label=log_name,
                expected_size=expected_size,
                timeout=30.0,
                progress_callback=cb,
                has_fallback=has_fallback,
                source_label=source_label,
            ):
                self._mark_route_result(use_proxy, prefix, success=True, is_api=False)
                return True
            self._mark_route_result(use_proxy, prefix, success=False, is_api=False)

        log_error(f"Не удалось загрузить {log_name} ни с одного источника.")
        return False

    def download_bytes_with_mirrors(
        self,
        direct_url: str,
        label_for_log: str = "",
        expected_size: int = 0,
    ) -> Optional[bytes]:
        """Downloads bytes directly into memory with live ProgressBar and automated failover."""
        log_name = label_for_log or "архива"
        log_info(f"Загрузка архива {BOLD}{log_name}{RESET}...")

        tmp_dest = f"/tmp/download_bytes_{os.getpid()}.tmp"
        if platform.system() == "Windows":
            tmp_dest = os.path.join(os.environ.get("TEMP", "."), f"download_bytes_{os.getpid()}.tmp")

        try:
            if self.download_file_with_mirrors(
                direct_url,
                tmp_dest,
                filename_for_log=log_name,
                expected_size=expected_size,
                probe_fastest=False,
            ):
                if os.path.isfile(tmp_dest):
                    with open(tmp_dest, "rb") as f:
                        return f.read()
        finally:
            if os.path.isfile(tmp_dest):
                try:
                    os.remove(tmp_dest)
                except Exception:
                    pass

        return None

    def fetch_github_api(self, endpoint_url: str, timeout: float = 5.0) -> Optional[Any]:
        """Queries GitHub REST API with mirror fallback, route caching, and strict timeout."""
        routes = self._order_routes(
            self._build_base_routes(endpoint_url),
            _PREFERRED_API_ROUTES,
            _DEMOTED_API_ROUTES,
        )

        if not shutil.which("curl"):
            log_error("Утилита curl не найдена для запроса GitHub API.")
            return None

        for api_url, use_proxy, prefix, _ in routes:
            try:
                curl_cmd = [
                    "curl", "-fsSL",
                    "--connect-timeout", "3",
                    "--max-time", str(int(timeout)),
                    "-H", f"User-Agent: {USER_AGENT}",
                    "-H", "Accept: application/vnd.github.v3+json",
                ]
                if use_proxy and self.proxy_url:
                    curl_cmd.extend(["-x", self._format_curl_proxy(self.proxy_url)])
                else:
                    curl_cmd.extend(["--noproxy", "*"])

                curl_cmd.append(api_url)
                res = subprocess.run(curl_cmd, capture_output=True, text=True, timeout=timeout + 1.0)
                if res.returncode == 0 and res.stdout.strip():
                    parsed = json.loads(res.stdout)
                    self._mark_route_result(use_proxy, prefix, success=True, is_api=True)
                    return parsed
            except Exception:
                pass
            self._mark_route_result(use_proxy, prefix, success=False, is_api=True)

        return None

    @staticmethod
    def compute_sha256(file_path: str) -> str:
        """Calculates SHA-256 hash of a local file."""
        h = hashlib.sha256()
        with open(file_path, "rb") as f:
            while chunk := f.read(65536):
                h.update(chunk)
        return h.hexdigest()
