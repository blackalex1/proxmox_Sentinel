from typing import Awaitable, Callable, Dict, List, Optional, Protocol, Tuple

SSHRunner = Callable[[str], Awaitable[Tuple[bool, str, str]]]


class RouterBackend(Protocol):
    """Unified interface for router OS backends (Linux/OpenWrt/Keenetic and OPNsense)."""

    async def ban_ip(self, ip: str, *, ssh_cmd: Optional[SSHRunner] = None) -> Tuple[bool, str]:
        ...

    async def unban_ip(self, ip: str, *, ssh_cmd: Optional[SSHRunner] = None) -> Tuple[bool, str]:
        ...

    async def ban_port(self, ip: str, port: int, proto: str, *, ssh_cmd: Optional[SSHRunner] = None) -> Tuple[bool, str]:
        ...

    async def unban_port(self, ip: str, port: int, proto: str, *, ssh_cmd: Optional[SSHRunner] = None) -> Tuple[bool, str]:
        ...

    async def allow_port(self, ip: str, port: int, proto: str, *, ssh_cmd: Optional[SSHRunner] = None) -> Tuple[bool, str]:
        ...

    async def disallow_port(self, ip: str, port: int, proto: str, *, ssh_cmd: Optional[SSHRunner] = None) -> Tuple[bool, str]:
        ...

    async def get_clients(self, *, ssh_cmd: Optional[SSHRunner] = None) -> List[Dict]:
        ...

    async def list_blocked_ips(self, *, ssh_cmd: Optional[SSHRunner] = None) -> Tuple[bool, Dict[str, List[str]], str]:
        ...

    async def setup_logging_rules(self, *, ssh_cmd: Optional[SSHRunner] = None, skip_remove: bool = False) -> bool:
        ...

    async def remove_logging_rules(self, *, ssh_cmd: Optional[SSHRunner] = None) -> None:
        ...
