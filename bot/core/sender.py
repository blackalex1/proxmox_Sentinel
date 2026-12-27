import time
import re
import logging
import asyncio
from typing import Any, Optional, Union, List

from unittest.mock import AsyncMock

from core.bot import bot
from core.config import settings
from core.rich import (
    HAS_RICH_API,
    build_rich_message,
    disable_custom_emoji_runtime,
    is_custom_emoji_enabled,
    is_custom_emoji_error,
    strip_custom_emojis_from_markup,
    strip_custom_emojis_from_rich_message,
)
from core.outbox import clean_html_for_telegram, is_network_error

_flood_cooldown: dict[int, float] = {}
_flood_cooldown_send: dict[int, float] = {}
_flood_cooldown_edit: dict[int, float] = {}
_last_send_time: dict[int, float] = {}
_throttle_locks: dict[tuple[int, int], asyncio.Lock] = {}


async def _throttle_chat(cid: int):
    """Guarantees at least 1.05s between consecutive messages to the same chat."""
    loop = asyncio.get_running_loop()
    lock_key = (id(loop), cid)
    if len(_throttle_locks) > 500:
        _throttle_locks.clear()
    lock = _throttle_locks.setdefault(lock_key, asyncio.Lock())
    async with lock:
        now = time.time()
        last = _last_send_time.get(cid, 0.0)
        diff = now - last
        if diff < 1.05:
            await asyncio.sleep(1.05 - diff)
        _last_send_time[cid] = time.time()


def _record_flood_cooldown(chat_id: Union[int, str], err_str: str, is_edit: bool = False):
    """Records retry_after cooldown for chat_id so we do not spam requests."""
    try:
        cid = int(chat_id)
        m = re.search(r'retry(?:_|\s+)after[:\s]+(\d+)', err_str, re.IGNORECASE)
        if not m:
            m = re.search(r'retry in (\d+) seconds', err_str, re.IGNORECASE)
        raw_secs = int(m.group(1)) if m else 60
        secs = min(raw_secs, 60)
        cooldown_until = time.time() + secs
        if is_edit:
            _flood_cooldown_edit[cid] = cooldown_until
        else:
            _flood_cooldown_send[cid] = cooldown_until
        _flood_cooldown[cid] = cooldown_until
        target = "edit" if is_edit else "send"
        logging.warning(f"Telegram flood cooldown active for chat_id={cid} ({target}) for {secs} seconds (Telegram requested: {raw_secs}s).")
    except Exception:
        pass


def _get_async_method(obj: Any, *names: str) -> Any:
    """Возвращает реальную/асинхронную (coroutine/AsyncMock) функцию из атрибутов объекта, игнорируя авто-MagicMock."""
    for name in names:
        fn = getattr(obj, name, None)
        if fn is None:
            continue
        if isinstance(fn, AsyncMock) or asyncio.iscoroutinefunction(fn):
            return fn
    return None


async def _dispatch_send_rich(rich_message: Any, chat_id: Union[int, str], reply_markup: Any, ephemeral_params: Any) -> Any:
    from aiogram.methods import SendRichMessage
    kwargs: dict[str, Any] = {}
    if reply_markup is not None:
        kwargs["reply_markup"] = reply_markup
    if ephemeral_params:
        kwargs["ephemeral_message_parameters"] = ephemeral_params
    if isinstance(bot, AsyncMock):
        return await bot(SendRichMessage(chat_id=chat_id, rich_message=rich_message, **kwargs))
    if getattr(type(bot), "__name__", "") != "Bot":
        send_fn = _get_async_method(bot, "_original_send_rich_message", "send_rich_message")
        if send_fn is not None:
            return await send_fn(chat_id=chat_id, rich_message=rich_message, **kwargs)
    return await bot(SendRichMessage(chat_id=chat_id, rich_message=rich_message, **kwargs))


async def _dispatch_edit_rich(rich_message: Any, chat_id: Union[int, str], message_id: int, reply_markup: Any) -> Any:
    from aiogram.methods import EditMessageText
    kwargs: dict[str, Any] = {}
    if reply_markup is not None:
        kwargs["reply_markup"] = reply_markup
    if isinstance(bot, AsyncMock):
        return await bot(EditMessageText(chat_id=chat_id, message_id=message_id, rich_message=rich_message, **kwargs))
    if getattr(type(bot), "__name__", "") != "Bot":
        edit_rich_fn = _get_async_method(bot, "_original_edit_rich_message", "edit_rich_message")
        if edit_rich_fn is not None:
            return await edit_rich_fn(chat_id=chat_id, message_id=message_id, rich_message=rich_message, **kwargs)
    return await bot(EditMessageText(chat_id=chat_id, message_id=message_id, rich_message=rich_message, **kwargs))


def _validate_rich_target_ids(chat_id: Any, message_id: Any = 0, *, require_message_id: bool = False) -> None:
    """Отклоняет не-строковые/не-целочисленные ID (например, MagicMock/AsyncMock), не давая outbox принимать мусор."""
    if isinstance(chat_id, bool) or not isinstance(chat_id, (int, str)):
        raise TypeError(f"Invalid chat_id type: {type(chat_id).__name__}")
    if require_message_id and (isinstance(message_id, bool) or not isinstance(message_id, int)):
        raise TypeError(f"Invalid message_id type: {type(message_id).__name__}")


async def send_rich_message(
    chat_id: Union[int, str],
    text: Any,
    parse_mode: str = "HTML",
    reply_markup: Any = None,
    ephemeral_params: Any = None
) -> Optional[Any]:
    """Отправка сообщения: напрямую через SendRichMessage при HAS_RICH_API, иначе через bot.send_message."""
    _validate_rich_target_ids(chat_id)
    cid = 0
    try:
        cid = int(chat_id)
        if time.time() < _flood_cooldown_send.get(cid, 0.0):
            try:
                from core.outbox import outbox
                await outbox.add_message(chat_id, text, parse_mode=parse_mode, reply_markup=reply_markup)
            except Exception:
                pass
            return None
        if cid:
            await _throttle_chat(cid)
    except Exception:
        pass

    eff_markup = reply_markup if is_custom_emoji_enabled() else strip_custom_emojis_from_markup(reply_markup)

    try:
        if HAS_RICH_API:
            rich_message = build_rich_message(text)
            if not is_custom_emoji_enabled():
                rich_message = strip_custom_emojis_from_rich_message(rich_message)
            try:
                return await _dispatch_send_rich(rich_message, chat_id, eff_markup, ephemeral_params)
            except Exception as emoji_err:
                if is_custom_emoji_error(emoji_err):
                    disable_custom_emoji_runtime()
                    rich_message = strip_custom_emojis_from_rich_message(rich_message)
                    eff_markup = strip_custom_emojis_from_markup(eff_markup)
                    return await _dispatch_send_rich(rich_message, chat_id, eff_markup, ephemeral_params)
                raise

        html_text = clean_html_for_telegram(text) if isinstance(text, str) else str(text)
        extra_kwargs = {"_skip_rich": True} if callable(getattr(bot, "_original_send_message", None)) else {}
        try:
            return await bot.send_message(
                chat_id, html_text, parse_mode="HTML", reply_markup=eff_markup, **extra_kwargs
            )
        except Exception as emoji_err:
            if is_custom_emoji_error(emoji_err):
                disable_custom_emoji_runtime()
                eff_markup = strip_custom_emojis_from_markup(eff_markup)
                return await bot.send_message(
                    chat_id, html_text, parse_mode="HTML", reply_markup=eff_markup, **extra_kwargs
                )
            raise
    except Exception as e:
        err_str = str(e)
        if "flood control" in err_str.lower() or "too many requests" in err_str.lower() or "retry after" in err_str.lower():
            _record_flood_cooldown(chat_id, err_str, is_edit=False)
            try:
                from core.outbox import outbox
                await outbox.add_message(chat_id, text, parse_mode=parse_mode, reply_markup=eff_markup)
            except Exception:
                pass
            return None
        if is_network_error(e):
            logging.warning(f"Network error sending message for chat_id={chat_id}, queueing to outbox: {e}")
            try:
                from core.outbox import outbox
                await outbox.add_message(chat_id, text, parse_mode=parse_mode, reply_markup=eff_markup)
            except Exception:
                pass
            return None
        logging.error(f"Failed to send message for chat_id={chat_id}: {e}")
        raise e


async def edit_rich_message(
    chat_id: Union[int, str],
    message_id: int,
    text: Any,
    parse_mode: str = "HTML",
    reply_markup: Any = None
) -> Optional[Any]:
    """Редактирование сообщения напрямую через rich EditMessageText или HTML bot.edit_message_text."""
    _validate_rich_target_ids(chat_id, message_id, require_message_id=True)
    cid = 0
    try:
        cid = int(chat_id)
        if time.time() < _flood_cooldown_edit.get(cid, 0.0):
            return await send_rich_message(chat_id, text, parse_mode=parse_mode, reply_markup=reply_markup)
        if cid:
            await _throttle_chat(cid)
    except Exception:
        pass

    eff_markup = reply_markup if is_custom_emoji_enabled() else strip_custom_emojis_from_markup(reply_markup)

    try:
        if HAS_RICH_API:
            rich_message = build_rich_message(text)
            if not is_custom_emoji_enabled():
                rich_message = strip_custom_emojis_from_rich_message(rich_message)
            try:
                return await _dispatch_edit_rich(rich_message, chat_id, message_id, eff_markup)
            except Exception as emoji_err:
                if is_custom_emoji_error(emoji_err):
                    disable_custom_emoji_runtime()
                    rich_message = strip_custom_emojis_from_rich_message(rich_message)
                    eff_markup = strip_custom_emojis_from_markup(eff_markup)
                    return await _dispatch_edit_rich(rich_message, chat_id, message_id, eff_markup)
                raise

        html_text = clean_html_for_telegram(text) if isinstance(text, str) else str(text)
        extra_kwargs = {"_skip_rich": True} if callable(getattr(bot, "_original_edit_message_text", None)) else {}
        try:
            return await bot.edit_message_text(
                chat_id=chat_id,
                message_id=message_id,
                text=html_text,
                parse_mode="HTML",
                reply_markup=eff_markup,
                **extra_kwargs,
            )
        except Exception as emoji_err:
            if is_custom_emoji_error(emoji_err):
                disable_custom_emoji_runtime()
                eff_markup = strip_custom_emojis_from_markup(eff_markup)
                return await bot.edit_message_text(
                    chat_id=chat_id,
                    message_id=message_id,
                    text=html_text,
                    parse_mode="HTML",
                    reply_markup=eff_markup,
                    **extra_kwargs,
                )
            raise
    except Exception as e:
        if "message is not modified" in str(e).lower():
            return None
        err_str = str(e)
        if "flood control" in err_str.lower() or "too many requests" in err_str.lower() or "retry after" in err_str.lower():
            _record_flood_cooldown(chat_id, err_str, is_edit=True)
            return await send_rich_message(chat_id, text, parse_mode=parse_mode, reply_markup=eff_markup)
        if is_network_error(e):
            logging.warning(f"Network error editing message {message_id} in chat_id={chat_id}, queueing to outbox: {e}")
            try:
                from core.outbox import outbox
                await outbox.add_edit(chat_id, message_id, text, parse_mode=parse_mode, reply_markup=eff_markup)
            except Exception:
                pass
            return None
        logging.error(f"Failed to edit message for chat_id={chat_id}: {e}")
        raise e



async def send_rich_message_draft(
    chat_id: Union[int, str],
    text: str,
    draft_id: int = 1,
    can_stop: bool = False,
    keep_on_stop: bool = False
) -> bool:
    """
    Отправка потокового драфта Rich Message (Bot API 10.1 - 10.3 / sendRichMessageDraft).
    Позволяет боту выводить процесс генерации или ожидания в реальном времени.
    """
    if hasattr(bot, "send_rich_message_draft"):
        try:
            rich_message = build_rich_message(text)
            res = await bot.send_rich_message_draft(
                chat_id=chat_id,
                draft_id=draft_id,
                rich_message=rich_message
            )
            return bool(res)
        except Exception as e:
            logging.debug(f"sendRichMessageDraft skipped: {e}")
    return False


_alert_broadcaster = None


def register_alert_broadcaster(broadcaster_fn) -> None:
    """Регистрирует внешний обработчик широковещательной рассылки алертов (например, Sentinel Deck)."""
    global _alert_broadcaster
    _alert_broadcaster = broadcaster_fn


async def send_alert_to_admins(
    text: Any,
    parse_mode: str = "HTML",
    reply_markup: Any = None
) -> None:
    """
    Отправка алертов всем администраторам с поддержкой Rich Message.
    """
    if _alert_broadcaster is not None:
        try:
            await _alert_broadcaster(text, parse_mode)
        except Exception as e:
            logging.debug(f"Deck broadcast skipped: {e}")

    admin_ids = settings.get_admin_ids()
    if not admin_ids:
        return
        
    for admin_id in admin_ids:
        try:
            await send_rich_message(admin_id, text, parse_mode=parse_mode, reply_markup=reply_markup)
        except Exception as e:
            logging.error(f"Failed to send admin alert to {admin_id}: {e}")


async def safe_callback_answer(callback: Any, *args, **kwargs) -> bool:
    """
    Безопасный ответ на callback query с перехватом TelegramBadRequest (query is too old / invalid).
    Возвращает True, если ответ успешно отправлен, или False, если запрос устарел или уже был отвечен.
    """
    if not callback:
        return False
    try:
        await callback.answer(*args, **kwargs)
        return True
    except Exception as e:
        err_msg = str(e).lower()
        if "query is too old" in err_msg or "query id is invalid" in err_msg or "query_id_invalid" in err_msg:
            logging.debug("Callback query %s expired or already answered: %s", getattr(callback, 'id', None), e)
        else:
            logging.warning("Error answering callback query %s: %s", getattr(callback, 'id', None), e)
        return False


_UNSET = object()


async def safe_edit_text(
    message: Any,
    text: str,
    *,
    parse_mode: Optional[str] = "HTML",
    reply_markup: Any = _UNSET,
    recreate_on_no_text: bool = False,
    text_as_kwarg: bool = False,
) -> tuple[Any, bool]:
    """
    Safely edits message text, ignoring 'message is not modified'.

    When recreate_on_no_text=True and editing fails because the message has no text
    ('there is no text in the message to edit'), deletes it and sends a fresh message via answer().
    Returns (message_or_replacement, changed).
    """
    if not message:
        return None, False
    edit_kwargs: dict[str, Any] = {}
    if parse_mode is not None:
        edit_kwargs["parse_mode"] = parse_mode
    if reply_markup is not _UNSET:
        edit_kwargs["reply_markup"] = reply_markup
    try:
        if text_as_kwarg:
            await message.edit_text(text=text, **edit_kwargs)
        else:
            await message.edit_text(text, **edit_kwargs)
        return message, True
    except Exception as e:
        err_msg = str(e).lower()
        if "message is not modified" in err_msg:
            return message, False
        if recreate_on_no_text and "there is no text in the message to edit" in err_msg:
            try:
                await message.delete()
            except Exception:
                pass
            if text_as_kwarg:
                replacement = await message.answer(text=text, **edit_kwargs)
            else:
                replacement = await message.answer(text, **edit_kwargs)
            return replacement, True
        raise

