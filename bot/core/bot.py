from typing import Optional
from aiogram import Bot, Dispatcher
from core.config import settings
from core.outbox import outbox


def create_bot(token: Optional[str] = None, *, patch_outbox: bool = True) -> Bot:
    """Создает инстанс Telegram-бота и при необходимости подключает исходящую очередь Outbox."""
    instance = Bot(token=token or settings.bot_token)
    if patch_outbox:
        outbox.patch_bot(instance)
    return instance


def create_dispatcher() -> Dispatcher:
    """Создает инстанс Dispatcher."""
    return Dispatcher()


bot = create_bot()
dp = create_dispatcher()
