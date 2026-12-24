import os
import json
import asyncio
import logging
import threading
import time
import re
from contextlib import nullcontext
import aiohttp
from typing import Optional, List, Dict, Any, Tuple
from unittest.mock import AsyncMock
from aiogram import Bot
from aiogram.exceptions import TelegramNetworkError, TelegramAPIError, TelegramRetryAfter
from aiohttp.client_exceptions import ClientError, ClientOSError
from core.config import settings
from core.env_utils import atomic_write_json
from core.telegram_html import (
    clean_html_for_telegram,
    clean_mixed_html_to_markdown,
    extract_outbox_dedup_key as _extract_dedup_key,
)
from core.rich import (
    HAS_RICH_API,
    InputRichMessage,
    build_rich_message,
    disable_custom_emoji_runtime,
    is_custom_emoji_enabled,
    is_custom_emoji_error,
    strip_custom_emojis_from_markup,
    strip_custom_emojis_from_rich_message,
)

NETWORK_ERRORS = (
    TelegramNetworkError,
    ClientError,
    ClientOSError,
    asyncio.TimeoutError,
    asyncio.IncompleteReadError,
    OSError,
)

NETWORK_KEYWORDS = ["connection", "timeout", "reset", "abort", "read", "socks", "proxy", "closed", "eof", "incomplete"]

def is_network_error(exc: Exception) -> bool:
    if isinstance(exc, NETWORK_ERRORS):
        return True
    err_msg = str(exc).lower()
    return any(x in err_msg for x in NETWORK_KEYWORDS)

logger = logging.getLogger(__name__)

# Путь к файлу очереди отложенных сообщений
OUTBOX_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'config', 'outbox_queue.json')

def _serialize_rich_message_for_disk(rich_msg: Any) -> Any:
    """Сериализует InputRichMessage для JSON-очереди outbox, безопасно заменяя несериализуемые буферы файлов."""
    if not hasattr(rich_msg, "model_dump"):
        return str(rich_msg)
    try:
        return {"__rich_message__": rich_msg.model_dump(exclude_none=True, mode="json")}
    except Exception:
        # Fallback if a block holds in-memory BufferedInputFile
        safe_blocks = []
        for blk in (getattr(rich_msg, "blocks", None) or []):
            if getattr(blk, "type", None) == "document":
                doc = getattr(blk, "document", None)
                media = getattr(doc, "media", None) if doc else None
                if not isinstance(media, str):
                    cap = getattr(getattr(blk, "caption", None), "text", None)
                    safe_blocks.append({"type": "paragraph", "text": str(cap or "📄 [Document omitted in offline queue]")})
                    continue
            try:
                safe_blocks.append(blk.model_dump(exclude_none=True, mode="json"))
            except Exception:
                safe_blocks.append({"type": "paragraph", "text": str(blk)})
        return {"__rich_message__": {"blocks": safe_blocks}}


def _rich_message_to_plain_text(content: Any) -> str:
    """Извлекает читаемый текст из InputRichMessage для текстового фолбэка outbox."""
    if isinstance(content, str):
        return content

    def _collect_blocks(block_list: Any) -> list[str]:
        collected: list[str] = []
        for blk in (block_list or []):
            txt = getattr(blk, "text", None)
            if isinstance(txt, str) and txt.strip():
                collected.append(txt.strip())
            elif isinstance(txt, list):
                joined = "".join(
                    t if isinstance(t, str) else str(getattr(t, "text", ""))
                    for t in txt
                ).strip()
                if joined:
                    collected.append(joined)
            nested = getattr(blk, "blocks", None)
            if nested:
                collected.extend(_collect_blocks(nested))
        return collected

    if hasattr(content, "blocks") and getattr(content, "blocks", None):
        parts = _collect_blocks(content.blocks)
        if parts:
            return "\n".join(parts)
    return str(content)


def _get_async_attr(obj: Any, name: str) -> Any:
    """Возвращает только реальный async-метод или AsyncMock, игнорируя авто-генерируемые MagicMock."""
    fn = getattr(obj, name, None)
    if fn is not None and (isinstance(fn, AsyncMock) or asyncio.iscoroutinefunction(fn)):
        return fn
    return None


class ResilientOutbox:
    """Менеджер отложенной отправки сообщений."""

    def __init__(self, outbox_file: Optional[str] = None, *, load_disk: bool = True):
        self._queue = []
        self._outbox_file = outbox_file
        self.lock = asyncio.Lock()
        self._state_rlock = threading.RLock()
        self._file_lock = threading.Lock()
        self.rate_limit_until = 0.0
        self._message_cooldowns: dict[tuple, float] = {}
        self._drop_requested = False
        self._generation = 0
        if load_disk:
            self.load_from_disk()

    def _target_outbox_file(self) -> str:
        return getattr(self, "_outbox_file", None) or OUTBOX_FILE

    def _get_state_lock(self):
        return getattr(self, "_state_rlock", nullcontext())

    def _get_file_lock(self):
        return getattr(self, "_file_lock", nullcontext())

    def has_pending(self) -> bool:
        """Возвращает True, если в очереди есть ожидающие сообщения."""
        return bool(self._queue)

    def pending_count(self) -> int:
        """Возвращает количество сообщений в очереди."""
        return len(self._queue)

    def get_pending_snapshot(self) -> list:
        """Возвращает копию списка ожидающих сообщений."""
        return list(self._queue)

    def enqueue_raw(self, item: dict, *, persist: bool = False) -> None:
        """Добавляет подготовленную запись в очередь (для миграций и тестов)."""
        self._drop_requested = False
        self._queue.append(item)
        if persist:
            self.save_to_disk()

    def clear_queue(self) -> int:
        """Мгновенно прерывает отправку, очищает очередь и возвращает число удалённых сообщений."""
        with self._get_state_lock():
            dropped_count = len(self._queue)
            self._drop_requested = True
            self._generation += 1
            self._queue = []
        self.save_to_disk()
        logger.info("[Outbox] Queue successfully cleared.")
        return dropped_count

    def drop_alerts_for_vmid(self, vmid: int, host_id: str = None) -> int:
        """Удаляет из очереди Outbox все ожидающие алерты для указанного VMID."""
        dropped = 0
        vmid_patterns = [f"LXC {vmid}", f"lxc_{vmid}", f"VMID {vmid}", f":{vmid}:"]
        new_queue = []

        if host_id:
            from modules.proxmox.api import proxmox_manager
            client = proxmox_manager.get_client(host_id)
            hid = client.host_id if client else host_id
            is_local = proxmox_manager.is_local_host(hid)
            node_key = proxmox_manager.lxc_node_key(hid, int(vmid))
            cb_ref = proxmox_manager.trusted_cb_ref(hid, int(vmid))
            label = client.display_name if client else hid
            other_markers = []
            for c in proxmox_manager.iter_clients():
                if c.host_id != hid:
                    other_markers.extend([f"[{c.display_name}]", f"lxc@{c.host_id}@", f"pve@{c.host_id}"])

            for item in self._queue:
                combined = f"{item.get('text', '')}\n{item.get('kwargs', {})}"
                if not is_local:
                    matched = (
                        node_key in combined
                        or f"trust_lxc:{cb_ref}" in combined
                        or f"untrust_lxc:{cb_ref}" in combined
                        or (f"[{label}]" in combined and (f"LXC {vmid}" in combined or f"VMID {vmid}" in combined))
                    )
                else:
                    matched = (
                        not any(m in combined for m in other_markers)
                        and any(p in combined for p in vmid_patterns)
                    )
                if matched:
                    dropped += 1
                else:
                    new_queue.append(item)
        else:
            for item in self._queue:
                text = str(item.get("text", ""))
                kwargs_str = str(item.get("kwargs", {}))
                if any(p in text or p in kwargs_str for p in vmid_patterns):
                    dropped += 1
                else:
                    new_queue.append(item)

        if dropped > 0:
            self._queue = new_queue
            self.save_to_disk()
            logger.info(f"[Outbox] Dropped {dropped} queued alert messages for LXC {vmid}.")
        return dropped

    def load_from_disk(self):
        """Загружает очередь сообщений с диска с автоматической очисткой и дедупликацией старых правок и дубликатов карточек."""
        target_file = self._target_outbox_file()
        if os.path.exists(target_file):
            try:
                with open(target_file, 'r', encoding='utf-8') as f:
                    serialized_queue = json.load(f)
                
                from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
                
                raw_queue = []
                for msg in serialized_queue:
                    if isinstance(msg.get("text"), dict) and "__rich_message__" in msg["text"]:
                        if HAS_RICH_API and InputRichMessage is not None:
                            try:
                                msg["text"] = InputRichMessage.model_validate(msg["text"]["__rich_message__"])
                            except Exception:
                                msg["text"] = _rich_message_to_plain_text(msg["text"]["__rich_message__"])
                        else:
                            msg["text"] = _rich_message_to_plain_text(msg["text"]["__rich_message__"])
                    if "kwargs" in msg:
                        kwargs = msg["kwargs"]
                        if "reply_markup" in kwargs and isinstance(kwargs["reply_markup"], dict):
                            try:
                                markup_dict = kwargs["reply_markup"]
                                if "inline_keyboard" in markup_dict:
                                    keyboard = []
                                    for row in markup_dict["inline_keyboard"]:
                                        new_row = []
                                        for btn in row:
                                            new_row.append(InlineKeyboardButton(**btn))
                                        keyboard.append(new_row)
                                    kwargs["reply_markup"] = InlineKeyboardMarkup(inline_keyboard=keyboard)
                            except Exception as e:
                                logger.error("outbox_error_deserializing_reply_markup", e)
                                kwargs["reply_markup"] = None
                    raw_queue.append(msg)
                    
                now = time.time()
                cleaned_queue = []
                seen_keys = {}
                for msg in raw_queue:
                    # Если правка старше 30 минут, это устаревший трафик — пропускаем
                    if msg.get("is_edit") and msg.get("timestamp") and (now - msg["timestamp"] > 1800):
                        continue
                        
                    dedup_key = _extract_dedup_key(msg)
                    if dedup_key:
                        if dedup_key in seen_keys:
                            cleaned_queue[seen_keys[dedup_key]] = msg
                        else:
                            seen_keys[dedup_key] = len(cleaned_queue)
                            cleaned_queue.append(msg)
                    else:
                        cleaned_queue.append(msg)
                        
                self._queue = cleaned_queue
                logger.info("outbox_deferred_messages_queue_loaded_items", len(self._queue))
            except Exception as e:
                logger.error("outbox_error_reading", target_file, e)
                self._queue = []
        else:
            self._queue = []

    def save_to_disk(self):
        """Сохраняет текущую очередь сообщений на диск."""
        target_file = self._target_outbox_file()
        try:
            with self._get_file_lock():
                with self._get_state_lock():
                    queue_snapshot = list(self._queue)
                os.makedirs(os.path.dirname(target_file), exist_ok=True)

                # Сериализуем копию очереди, чтобы не портить объекты в памяти
                serialized_queue = []
                for msg in queue_snapshot:
                    msg_copy = msg.copy()
                    if InputRichMessage is not None and isinstance(msg_copy.get("text"), InputRichMessage):
                        msg_copy["text"] = _serialize_rich_message_for_disk(msg_copy["text"])
                    if "kwargs" in msg_copy:
                        kwargs_copy = msg_copy["kwargs"].copy()
                        if "reply_markup" in kwargs_copy and kwargs_copy["reply_markup"] is not None:
                            markup = kwargs_copy["reply_markup"]
                            if hasattr(markup, "model_dump"):
                                kwargs_copy["reply_markup"] = markup.model_dump(exclude_none=True)
                            elif hasattr(markup, "dict"):
                                kwargs_copy["reply_markup"] = markup.dict(exclude_none=True)
                            else:
                                try:
                                    kwargs_copy["reply_markup"] = dict(markup)
                                except Exception:
                                    pass
                        msg_copy["kwargs"] = kwargs_copy
                    serialized_queue.append(msg_copy)

                atomic_write_json(target_file, serialized_queue, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.error("outbox_error_saving_queue_disk", e)

    async def add_message(self, chat_id, text, **kwargs):
        """Добавляет сообщение в очередь с авто-дедупликацией карточек и меню."""
        async with self.lock:
            self._drop_requested = False
            # Формируем структуру сообщения
            msg_data = {
                "chat_id": chat_id,
                "text": text,
                "kwargs": kwargs,
                "timestamp": time.time()
            }
            dedup_key = _extract_dedup_key(msg_data)
            if dedup_key:
                existing_idx = None
                for idx, item in enumerate(self._queue):
                    if not item.get("is_edit") and _extract_dedup_key(item) == dedup_key:
                        existing_idx = idx
                        break
                if existing_idx is not None:
                    self._queue[existing_idx] = msg_data
                    await asyncio.to_thread(self.save_to_disk)
                    logger.info("outbox_message_updated_in_queue_total", chat_id, len(self._queue))
                    return

            self._queue.append(msg_data)
            await asyncio.to_thread(self.save_to_disk)
            logger.info("outbox_message_added_deferred_queue_total", chat_id, len(self._queue))

    async def add_edit(self, chat_id, message_id, text, **kwargs):
        """Добавляет запрос на редактирование сообщения в очередь с авто-дедупликацией."""
        async with self.lock:
            self._drop_requested = False
            # Дедупликация: если в очереди уже есть запрос на редактирование этого же сообщения, обновляем его
            existing_idx = None
            for idx, item in enumerate(self._queue):
                if item.get("is_edit") and item.get("chat_id") == chat_id and item.get("message_id") == message_id:
                    existing_idx = idx
                    break

            msg_data = {
                "chat_id": chat_id,
                "message_id": message_id,
                "text": text,
                "kwargs": kwargs,
                "is_edit": True,
                "timestamp": time.time()
            }
            if existing_idx is not None:
                self._queue[existing_idx] = msg_data
            else:
                self._queue.append(msg_data)
            await asyncio.to_thread(self.save_to_disk)
            logger.info("outbox_edit_added_deferred_queue_total", chat_id, message_id, len(self._queue))

    @staticmethod
    def _format_outbox_text(text: Any, parse_mode: Optional[str], idx: int, total_count: int) -> Tuple[str, str]:
        text_str = _rich_message_to_plain_text(text) if not isinstance(text, str) else text
        actual_parse_mode = parse_mode
        if parse_mode and parse_mode.lower() == "html" and isinstance(text_str, str):
            if (
                re.search(r'^#\s+', text_str, re.MULTILINE)
                or re.search(r'^###\s+', text_str, re.MULTILINE)
                or ('| ---' in text_str)
                or ('| :---' in text_str)
                or re.search(r'^---\s*$', text_str, re.MULTILINE)
            ):
                actual_parse_mode = "markdown"

        from core.messages.keyboards import get_outbox_queue_tag

        if actual_parse_mode and actual_parse_mode.lower() in ("markdown", "markdownv2"):
            cleaned_text = clean_mixed_html_to_markdown(text_str)
            queue_tag = get_outbox_queue_tag(idx, total_count, markdown=True)
            return f"{cleaned_text}{queue_tag}", actual_parse_mode

        cleaned_text = clean_html_for_telegram(text_str)
        queue_tag = get_outbox_queue_tag(idx, total_count, markdown=False)
        return f"{cleaned_text}{queue_tag}", "HTML"

    async def flush_queue(self, bot: Bot):
        """
        Пытается отправить все сообщения из очереди.
        Не удерживает lock на время сетевых вызовов и sleep.
        """
        if not self._queue:
            return

        if time.time() < self.rate_limit_until:
            return

        async with self.lock:
            if not self._queue:
                return
            if self._drop_requested:
                logger.info("[Outbox] Drop requested, clearing remaining queue immediately.")
                self._queue = []
                self._drop_requested = False
                await asyncio.to_thread(self.save_to_disk)
                return
            snapshot = list(self._queue)
            self._queue = []
            start_gen = self._generation

        total_count = len(snapshot)
        logger.info("outbox_starting_transmission_deferred_messages_items", total_count)
        remaining_queue = []

        for idx, msg in enumerate(snapshot, 1):
            if self._drop_requested or self._generation != start_gen:
                logger.info("[Outbox] Drop requested, clearing remaining queue immediately.")
                remaining_queue = []
                self._drop_requested = False
                break

            chat_id = msg["chat_id"]
            text = msg["text"]
            kwargs = msg.get("kwargs", {}).copy()
            is_edit = msg.get("is_edit", False)
            message_id = msg.get("message_id")
            msg_key = (chat_id, message_id) if is_edit and chat_id and message_id else None
            if msg_key and time.time() < self._message_cooldowns.get(msg_key, 0):
                remaining_queue.append(msg)
                continue

            from core.messages.keyboards import get_outbox_queue_tag
            queue_tag = get_outbox_queue_tag(idx, total_count, markdown=False)

            try:
                parse_mode = kwargs.get("parse_mode", "HTML")
                reply_markup = kwargs.get("reply_markup", None)
                if InputRichMessage is not None and isinstance(text, InputRichMessage):
                    rich_text = text
                else:
                    rich_text = f"{text}{queue_tag}"

                if is_edit:
                    rich_edit = await self._edit_rich_message_impl(
                        bot, chat_id, message_id, rich_text, parse_mode=parse_mode, reply_markup=reply_markup
                    )
                    if rich_edit:
                        logger.info("outbox_message_successfully_edited_as_rich", chat_id, message_id, idx, total_count)
                        await asyncio.sleep(1.05)
                        continue

                    resilient_text, out_parse_mode = self._format_outbox_text(text, parse_mode, idx, total_count)
                    kwargs['parse_mode'] = out_parse_mode
                    await bot._original_edit_message_text(
                        chat_id=chat_id, message_id=message_id, text=resilient_text, **kwargs
                    )
                    logger.info("outbox_message_successfully_edited_queue", chat_id, message_id, idx, total_count)
                    await asyncio.sleep(1.05)
                else:
                    rich_msg = await self._send_rich_message_impl(
                        bot, chat_id, rich_text, parse_mode=parse_mode, reply_markup=reply_markup
                    )
                    if rich_msg:
                        logger.info("outbox_message_successfully_delivered_as_rich", chat_id, idx, total_count)
                        await asyncio.sleep(1.05)
                        continue

                    resilient_text, out_parse_mode = self._format_outbox_text(text, parse_mode, idx, total_count)
                    kwargs['parse_mode'] = out_parse_mode
                    await bot._original_send_message(chat_id, resilient_text, **kwargs)
                    logger.info("outbox_message_successfully_delivered_queue", chat_id, idx, total_count)
                    await asyncio.sleep(1.05)
            except NETWORK_ERRORS as e:
                logger.warning("outbox_network_error_sending_message_suspending", chat_id, e)
                remaining_queue.append(msg)
                remaining_queue.extend(snapshot[idx:])
                break
            except TelegramRetryAfter as e:
                logger.warning("outbox_telegram_flood_control_limit_exceeded", e.retry_after)
                if msg_key:
                    self._message_cooldowns[msg_key] = time.time() + min(e.retry_after, 300)
                if is_edit:
                    logger.warning("[Outbox] Discarding stale edit for message %s due to flood control (%s s)", message_id, e.retry_after)
                    continue
                else:
                    self.rate_limit_until = time.time() + min(e.retry_after, 60)
                    remaining_queue.append(msg)
                    remaining_queue.extend(snapshot[idx:])
                    await asyncio.sleep(min(e.retry_after, 5))
                    break
            except TelegramAPIError as e:
                logger.error("outbox_telegram_api_error_sending_message", chat_id, e)
            except Exception as e:
                if is_network_error(e):
                    logger.warning("outbox_network_error_sending_message_suspending", chat_id, e)
                    remaining_queue.append(msg)
                    remaining_queue.extend(snapshot[idx:])
                    break
                logger.error("outbox_unknown_error_sending_message_deleted", chat_id, e)

        async with self.lock:
            if self._generation == start_gen:
                self._queue = remaining_queue + self._queue
            await asyncio.to_thread(self.save_to_disk)

    async def _send_rich_message_impl(self, bot: Bot, chat_id, text, parse_mode="HTML", reply_markup=None, ephemeral_params=None):
        send_method = _get_async_attr(bot, "_original_send_rich_message")
        if not (HAS_RICH_API and send_method):
            return None
        rich_message = build_rich_message(text)
        eff_markup = reply_markup if is_custom_emoji_enabled() else strip_custom_emojis_from_markup(reply_markup)
        if not is_custom_emoji_enabled():
            rich_message = strip_custom_emojis_from_rich_message(rich_message)
        kwargs = {}
        if eff_markup is not None:
            kwargs["reply_markup"] = eff_markup
        if ephemeral_params:
            kwargs["ephemeral_message_parameters"] = ephemeral_params
        try:
            return await send_method(chat_id=chat_id, rich_message=rich_message, **kwargs)
        except Exception as emoji_err:
            if is_custom_emoji_error(emoji_err):
                disable_custom_emoji_runtime()
                rich_message = strip_custom_emojis_from_rich_message(rich_message)
                if eff_markup is not None:
                    kwargs["reply_markup"] = strip_custom_emojis_from_markup(eff_markup)
                return await send_method(chat_id=chat_id, rich_message=rich_message, **kwargs)
            raise

    async def _edit_rich_message_impl(self, bot: Bot, chat_id, message_id, text, parse_mode="HTML", reply_markup=None):
        edit_method = _get_async_attr(bot, "_original_edit_rich_message")
        if not (HAS_RICH_API and edit_method):
            return None
        rich_message = build_rich_message(text)
        eff_markup = reply_markup if is_custom_emoji_enabled() else strip_custom_emojis_from_markup(reply_markup)
        if not is_custom_emoji_enabled():
            rich_message = strip_custom_emojis_from_rich_message(rich_message)
        kwargs = {}
        if eff_markup is not None:
            kwargs["reply_markup"] = eff_markup
        try:
            return await edit_method(chat_id=chat_id, message_id=message_id, rich_message=rich_message, **kwargs)
        except Exception as emoji_err:
            if is_custom_emoji_error(emoji_err):
                disable_custom_emoji_runtime()
                rich_message = strip_custom_emojis_from_rich_message(rich_message)
                if eff_markup is not None:
                    kwargs["reply_markup"] = strip_custom_emojis_from_markup(eff_markup)
                return await edit_method(chat_id=chat_id, message_id=message_id, rich_message=rich_message, **kwargs)
            raise

    def patch_bot(self, bot: Bot):
        """Динамически подменяет метод send_message и edit_message_text у инстанса бота."""
        # Сохраняем оригинальные методы
        bot._original_send_message = bot.send_message
        bot._original_edit_message_text = bot.edit_message_text
        if hasattr(type(bot), "send_rich_message"):
            bot._original_send_rich_message = bot.send_rich_message
        if hasattr(type(bot), "edit_rich_message"):
            bot._original_edit_rich_message = bot.edit_rich_message
        elif HAS_RICH_API and getattr(type(bot), "__name__", "") == "Bot":
            async def _edit_rich_via_edit_message_text(*, chat_id, message_id, rich_message, **kw):
                return await bot._original_edit_message_text(
                    chat_id=chat_id, message_id=message_id, text=None, rich_message=rich_message, **kw
                )
            bot._original_edit_rich_message = _edit_rich_via_edit_message_text
        
        async def resilient_send_message(chat_id, text, *args, **kwargs):
            skip_rich = bool(kwargs.pop("_skip_rich", False))
            parse_mode = kwargs.get("parse_mode", "HTML")
            reply_markup = kwargs.get("reply_markup", None)

            original_text = text
            original_kwargs = kwargs.copy()

            if time.time() < self.rate_limit_until:
                logger.warning("[Outbox] Bot is currently rate-limited. Queueing message to outbox.")
                await self.add_message(chat_id, original_text, **original_kwargs)
                return None

            try:
                from core.rich import HAS_RICH_API
                if HAS_RICH_API and not skip_rich and _get_async_attr(bot, "_original_send_rich_message") is not None:
                    return await self._send_rich_message_impl(
                        bot, chat_id, text, parse_mode=parse_mode, reply_markup=reply_markup
                    )

                if not is_custom_emoji_enabled() and kwargs.get("reply_markup") is not None:
                    kwargs["reply_markup"] = strip_custom_emojis_from_markup(kwargs["reply_markup"])
                cleaned_text = clean_html_for_telegram(text)
                kwargs['parse_mode'] = "HTML"
                try:
                    return await bot._original_send_message(chat_id, cleaned_text, *args, **kwargs)
                except Exception as emoji_err:
                    if is_custom_emoji_error(emoji_err) and kwargs.get("reply_markup") is not None:
                        disable_custom_emoji_runtime()
                        kwargs["reply_markup"] = strip_custom_emojis_from_markup(kwargs["reply_markup"])
                        return await bot._original_send_message(chat_id, cleaned_text, *args, **kwargs)
                    raise
            except TelegramRetryAfter as e:
                logger.warning("[Outbox] Telegram flood control limit exceeded. Delaying for %s seconds. Redirecting to outbox.", e.retry_after)
                self.rate_limit_until = time.time() + min(e.retry_after, 60)
                await self.add_message(chat_id, original_text, **original_kwargs)
                return None
            except Exception as e:
                if is_network_error(e):
                    logger.warning("outbox_network_failure_sending_message_redirecting", chat_id, e)
                    await self.add_message(chat_id, original_text, **original_kwargs)
                    return None
                raise e

        bot.send_message = resilient_send_message

        async def resilient_edit_message_text(*args, **kwargs):
            skip_rich = bool(kwargs.pop("_skip_rich", False))
            args_list = list(args)
            text = kwargs.get('text')
            if not text and args_list:
                text = args_list[0]

            chat_id = kwargs.get('chat_id')
            if not chat_id and len(args_list) > 1:
                chat_id = args_list[1]

            message_id = kwargs.get('message_id')
            if not message_id and len(args_list) > 2:
                message_id = args_list[2]

            parse_mode = kwargs.get('parse_mode', 'HTML')
            reply_markup = kwargs.get('reply_markup')

            original_text = text
            original_kwargs = kwargs.copy()
            for k in ('text', 'chat_id', 'message_id'):
                original_kwargs.pop(k, None)

            now = time.time()
            msg_key = (chat_id, message_id) if chat_id and message_id else None
            if msg_key and now < self._message_cooldowns.get(msg_key, 0):
                await self.add_edit(chat_id, message_id, original_text, **original_kwargs)
                return None

            if now < self.rate_limit_until:
                logger.warning("[Outbox] Bot is currently rate-limited. Queueing edit for message %s in chat %s.", message_id, chat_id)
                await self.add_edit(chat_id, message_id, original_text, **original_kwargs)
                return None

            try:
                from core.rich import HAS_RICH_API
                if HAS_RICH_API and not skip_rich and _get_async_attr(bot, "_original_edit_rich_message") is not None and chat_id and message_id and text:
                    return await self._edit_rich_message_impl(
                        bot, chat_id, message_id, text, parse_mode=parse_mode, reply_markup=reply_markup
                    )

                if kwargs.get("rich_message") is not None and not text:
                    rm_arg = kwargs["rich_message"]
                    if not is_custom_emoji_enabled():
                        rm_arg = strip_custom_emojis_from_rich_message(rm_arg)
                        kwargs["rich_message"] = rm_arg
                        if kwargs.get("reply_markup") is not None:
                            kwargs["reply_markup"] = strip_custom_emojis_from_markup(kwargs["reply_markup"])
                    try:
                        return await bot._original_edit_message_text(*args_list, **kwargs)
                    except Exception as emoji_err:
                        if is_custom_emoji_error(emoji_err):
                            disable_custom_emoji_runtime()
                            kwargs["rich_message"] = strip_custom_emojis_from_rich_message(rm_arg)
                            if kwargs.get("reply_markup") is not None:
                                kwargs["reply_markup"] = strip_custom_emojis_from_markup(kwargs["reply_markup"])
                            return await bot._original_edit_message_text(*args_list, **kwargs)
                        raise

                if not is_custom_emoji_enabled() and kwargs.get("reply_markup") is not None:
                    kwargs["reply_markup"] = strip_custom_emojis_from_markup(kwargs["reply_markup"])
                cleaned_text = clean_html_for_telegram(text)
                kwargs['parse_mode'] = "HTML"
                if 'text' in kwargs:
                    kwargs['text'] = cleaned_text
                elif args_list:
                    args_list[0] = cleaned_text

                try:
                    return await bot._original_edit_message_text(*args_list, **kwargs)
                except Exception as emoji_err:
                    if is_custom_emoji_error(emoji_err) and kwargs.get("reply_markup") is not None:
                        disable_custom_emoji_runtime()
                        kwargs["reply_markup"] = strip_custom_emojis_from_markup(kwargs["reply_markup"])
                        return await bot._original_edit_message_text(*args_list, **kwargs)
                    raise
            except TelegramRetryAfter as e:
                logger.warning("[Outbox] Telegram flood control limit exceeded on edit (msg %s). Delaying for %s seconds.", message_id, e.retry_after)
                if msg_key:
                    self._message_cooldowns[msg_key] = time.time() + min(e.retry_after, 300)
                if e.retry_after <= 15:
                    self.rate_limit_until = time.time() + e.retry_after
                if e.retry_after <= 300:
                    await self.add_edit(chat_id, message_id, original_text, **original_kwargs)
                else:
                    logger.warning("[Outbox] Discarding edit for message %s due to huge cooldown (%s s)", message_id, e.retry_after)
                return None
            except Exception as e:
                if is_network_error(e):
                    logger.warning("outbox_network_failure_editing_message_redirecting", chat_id, message_id, e)
                    await self.add_edit(chat_id, message_id, original_text, **original_kwargs)
                    return None
                raise e
            
        bot.edit_message_text = resilient_edit_message_text
        logger.info("outbox_bot_successfully_patched_all_outgoing")


# Глобальный инстанс исходящей очереди
OutboxManager = ResilientOutbox
outbox = ResilientOutbox()

async def outbox_sender_loop(bot: Bot):
    """Фоновый цикл отправки отложенных сообщений."""
    logger.info("outbox_background_deferred_delivery_service_successfully")
    backoff = 5
    while True:
        try:
            await asyncio.sleep(5)
            if outbox.has_pending():
                await outbox.flush_queue(bot)
            backoff = 5
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.error("outbox_error_sending_loop", e)
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 60)
