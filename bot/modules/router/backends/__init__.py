from typing import Optional

from core.config import settings
from .base import RouterBackend
from .linux import LinuxRouterBackend


def get_router_backend(router_type: Optional[str] = None) -> RouterBackend:
    """Returns the configured router OS backend instance."""
    kind = (router_type or getattr(settings, "router_type", "openwrt") or "openwrt").strip().lower()
    if kind == "opnsense":
        from .opnsense import OPNsenseRouterBackend
        return OPNsenseRouterBackend()
    return LinuxRouterBackend(router_type=kind)
