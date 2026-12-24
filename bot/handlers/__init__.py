from aiogram import Router
from .base import router as base_router
from .status import router as status_router
from .history import router as history_router
from .ban_center import router as ban_center_router
from .spectre import router as spectre_router
from .whitelist import router as whitelist_router
from .trusted_lxc import router as trusted_lxc_router
from .threats import router as threats_router
from .ssh_alerts import router as ssh_alerts_router

router = Router(name="core_router")
router.include_router(base_router)
router.include_router(status_router)
router.include_router(history_router)
router.include_router(ban_center_router)
router.include_router(spectre_router)
router.include_router(whitelist_router)
router.include_router(trusted_lxc_router)
router.include_router(threats_router)
router.include_router(ssh_alerts_router)

