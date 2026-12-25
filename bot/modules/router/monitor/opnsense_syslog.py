import asyncio
import ipaddress
import logging
import socket
import time
from typing import Any, Callable, List, Optional, Sequence, Tuple, Union

from core.config import settings
from modules.router.ssh import _worker_loop
from .opnsense_worker import (
    NUM_OPNSENSE_WORKERS,
    OPNSENSE_QUEUE_MAXSIZE,
    handle_router_filterlog_line,
)
from .rules import setup_router_logging_rules

IPNetwork = Union[ipaddress.IPv4Network, ipaddress.IPv6Network]
_RATE_LIMIT_SECONDS = 60.0


def _normalize_ip(raw_ip: str) -> Optional[Union[ipaddress.IPv4Address, ipaddress.IPv6Address]]:
    """Normalizes a socket peer address (strips IPv6 zone ID and unwraps IPv4-mapped IPv6)."""
    s = (raw_ip or "").strip()
    if not s:
        return None
    if "%" in s:
        s = s.split("%", 1)[0]
    try:
        ip_obj = ipaddress.ip_address(s)
    except ValueError:
        return None
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped:
        return ip_obj.ipv4_mapped
    return ip_obj


def is_candidate_filterlog_line(line: str) -> bool:
    """Returns True if line is an OPNsense filterlog syslog entry or raw pflog CSV."""
    if not line:
        return False
    if "filterlog" in line:
        return True
    return line.count(",") >= 8 and (",in," in line or ",out," in line)


class AllowedSourceFilter:
    """Fast in-memory sender IP allowlist for UDP OPNsense syslog packets."""

    def __init__(self, specs: Optional[Sequence[str]] = None) -> None:
        self._raw_specs: List[str] = [str(s).strip() for s in (specs or []) if str(s).strip()]
        self._allow_all: bool = False
        self._networks: List[IPNetwork] = []
        self._compile()

    @classmethod
    def from_config(cls, explicit_specs: Optional[Sequence[str]] = None) -> "AllowedSourceFilter":
        specs = list(explicit_specs) if explicit_specs is not None else settings.get_opnsense_syslog_allowed_ips()
        return cls(specs)

    def _compile(self) -> None:
        self._allow_all = False
        self._networks = []

        for spec in self._raw_specs:
            if spec in ("*", "any", "0.0.0.0/0", "::/0"):
                self._allow_all = True
                return
            if self._try_add_network(spec):
                continue
            self._resolve_hostname(spec)

    def _try_add_network(self, value: str) -> bool:
        try:
            net = ipaddress.ip_network(value, strict=False)
            if net not in self._networks:
                self._networks.append(net)
            return True
        except ValueError:
            return False

    def _resolve_hostname(self, hostname: str) -> None:
        try:
            infos = socket.getaddrinfo(hostname, None, type=socket.SOCK_DGRAM)
        except OSError:
            return
        for info in infos:
            addr = info[4][0] if info and len(info) > 4 and info[4] else ""
            ip_obj = _normalize_ip(addr)
            if ip_obj is not None:
                self._try_add_network(str(ip_obj))

    def allows(self, peer_ip: str) -> bool:
        """Returns True if datagrams from peer_ip are permitted."""
        if self._allow_all:
            return True
        ip_obj = _normalize_ip(peer_ip)
        if ip_obj is None:
            return False
        for net in self._networks:
            if ip_obj.version == net.version and ip_obj in net:
                return True
        return False

    def describe(self) -> List[str]:
        return list(self._raw_specs)


class _FilterlogSyslogProtocol(asyncio.DatagramProtocol):
    """Asyncio UDP DatagramProtocol receiving OPNsense remote syslog lines."""

    def __init__(
        self,
        queue: asyncio.Queue,
        source_filter: AllowedSourceFilter,
        on_closed: Optional[Callable[[], None]] = None,
    ) -> None:
        self._queue = queue
        self._source_filter = source_filter
        self._on_closed = on_closed
        self._last_drop_log: dict[str, float] = {}
        self._last_qfull_log: float = 0.0

    def datagram_received(self, data: bytes, addr: Tuple[Any, ...]) -> None:
        peer_ip = str(addr[0]) if addr else ""
        if not self._source_filter.allows(peer_ip):
            now = time.monotonic()
            last = self._last_drop_log.get(peer_ip, 0.0)
            if now - last >= _RATE_LIMIT_SECONDS:
                self._last_drop_log[peer_ip] = now
                logging.warning("router_ips_opnsense_syslog_dropped_untrusted", peer_ip or "unknown")
            return

        text = data.decode("utf-8", errors="ignore").replace("\x00", "")
        if not text:
            return

        for raw_line in text.splitlines():
            line = raw_line.strip()
            if not is_candidate_filterlog_line(line):
                continue
            try:
                self._queue.put_nowait(line)
            except asyncio.QueueFull:
                now = time.monotonic()
                if now - self._last_qfull_log >= _RATE_LIMIT_SECONDS:
                    self._last_qfull_log = now
                    logging.warning("router_ips_opnsense_syslog_queue_full")
                break

    def error_received(self, exc: Exception) -> None:
        logging.warning("router_ips_opnsense_syslog_socket_error", exc)

    def connection_lost(self, exc: Optional[Exception]) -> None:
        if exc is not None:
            logging.warning("router_ips_opnsense_syslog_socket_error", exc)
        if self._on_closed is not None:
            self._on_closed()


async def monitor_router_opnsense_syslog(
    bind_host: Optional[str] = None,
    bind_port: Optional[int] = None,
    allowed_ips: Optional[Sequence[str]] = None,
    ready_callback: Optional[Callable[[Tuple[str, int]], None]] = None,
) -> None:
    """Listens for OPNsense filterlog lines sent over UDP Remote Syslog (no SSH needed)."""
    if not settings.router_monitor_enable:
        logging.warning("router_ips_router_monitoring_is_disabled_in_2")
        return

    await setup_router_logging_rules()

    host = (
        bind_host
        if bind_host is not None
        else (getattr(settings, "opnsense_syslog_host", "0.0.0.0") or "0.0.0.0")
    )
    port = int(
        bind_port
        if bind_port is not None
        else getattr(settings, "opnsense_syslog_port", 5514)
    )

    while settings.router_monitor_enable:
        source_filter = AllowedSourceFilter.from_config(allowed_ips)
        queue: asyncio.Queue = asyncio.Queue(maxsize=OPNSENSE_QUEUE_MAXSIZE)
        closed_event = asyncio.Event()
        protocol = _FilterlogSyslogProtocol(
            queue=queue,
            source_filter=source_filter,
            on_closed=closed_event.set,
        )
        transport: Optional[asyncio.DatagramTransport] = None
        workers = [
            asyncio.create_task(
                _worker_loop(queue, handle_router_filterlog_line, "error_processing_router_filterlog")
            )
            for _ in range(NUM_OPNSENSE_WORKERS)
        ]

        try:
            loop = asyncio.get_running_loop()
            family = socket.AF_INET6 if ":" in host else socket.AF_INET
            transport, _ = await loop.create_datagram_endpoint(
                lambda: protocol,
                local_addr=(host, port),
                family=family,
            )
            sockname = transport.get_extra_info("sockname")
            actual_host = str(sockname[0]) if isinstance(sockname, (tuple, list)) and len(sockname) >= 2 else host
            actual_port = int(sockname[1]) if isinstance(sockname, (tuple, list)) and len(sockname) >= 2 else port

            logging.info(
                "router_ips_listening_opnsense_syslog",
                actual_host,
                actual_port,
                ", ".join(source_filter.describe()) or "none",
            )
            if ready_callback is not None:
                ready_callback((actual_host, actual_port))

            await closed_event.wait()
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logging.error("router_ips_error_opnsense_syslog", host, port, e)
        finally:
            if transport is not None:
                transport.close()
            for worker in workers:
                worker.cancel()
            await asyncio.gather(*workers, return_exceptions=True)

        if not settings.router_monitor_enable:
            break
        logging.info("router_ips_restarting_opnsense_syslog")
        await asyncio.sleep(15)
