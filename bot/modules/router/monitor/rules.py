from modules.router.backends import get_router_backend
from modules.router.router import run_router_ssh_cmd


async def setup_router_logging_rules() -> bool:
    """Настраивает правила логирования чувствительных портов на роутере."""
    from core.config import settings
    if settings.router_monitor_enable:
        await remove_router_logging_rules()
    return await get_router_backend().setup_logging_rules(ssh_cmd=run_router_ssh_cmd, skip_remove=True)


async def remove_router_logging_rules() -> None:
    """Удаляет настроенные правила логирования на роутере."""
    await get_router_backend().remove_logging_rules(ssh_cmd=run_router_ssh_cmd)
