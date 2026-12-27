# bot/core/rich.py
"""
Модуль поддержки нативных Rich Messages (Telegram Bot API 10.1 - 10.3).
Предоставляет парсер текстовой разметки в структуры RichTextUnion и конвертер
Markdown/HTML документов в валидный список блоков InputRichMessage.
"""

import logging
import re
from typing import Union, List, Any, Optional, Dict

from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)

try:
    from aiogram.types import (
        InputRichMessage,
        InputRichBlockSectionHeading,
        InputRichBlockDivider,
        InputRichBlockParagraph,
        InputRichBlockTable,
        RichBlockTableCell,
        InputRichBlockDetails,
        InputRichBlockPreformatted,
        InputRichBlockList,
        InputRichBlockListItem,
        RichTextBold,
        RichTextCode,
        RichTextItalic,
        RichTextUnderline,
        RichTextStrikethrough,
        RichTextSpoiler,
        RichTextUrl,
        RichTextUnion,
    )
    HAS_RICH_API = True
except (ImportError, AttributeError):
    HAS_RICH_API = False
    InputRichMessage = None
    InputRichBlockSectionHeading = None
    InputRichBlockDivider = None
    InputRichBlockParagraph = None
    InputRichBlockTable = None
    RichBlockTableCell = None
    InputRichBlockDetails = None
    InputRichBlockPreformatted = None
    InputRichBlockList = None
    InputRichBlockListItem = None
    RichTextBold = str
    RichTextCode = str
    RichTextItalic = str
    RichTextUnderline = str
    RichTextStrikethrough = str
    RichTextSpoiler = str
    RichTextUrl = str
    RichTextUnion = Any

try:
    from aiogram.types import (
        InputRichBlockButtons,
        InputRichBlockDocument,
        RichBlockCaption,
        RichMessageButton,
        RichTextButton,
        RichTextCustomEmoji,
        DisabledButton,
        InputMediaDocument,
    )
    HAS_RICH_BUTTONS_API = True
    HAS_RICH_DOCUMENT_API = True
except (ImportError, AttributeError):
    InputRichBlockButtons = None
    InputRichBlockDocument = None
    RichBlockCaption = None
    RichMessageButton = None
    RichTextButton = None
    RichTextCustomEmoji = None
    DisabledButton = None
    InputMediaDocument = None
    HAS_RICH_BUTTONS_API = False
    HAS_RICH_DOCUMENT_API = False

try:
    from aiogram.types import (
        CopyTextButton,
        InputRichBlockBlockQuotation,
        InputRichBlockFooter,
        RichTextDateTime,
        RichTextMarked,
    )
except (ImportError, AttributeError):
    CopyTextButton = None
    InputRichBlockBlockQuotation = None
    InputRichBlockFooter = None
    RichTextDateTime = None
    RichTextMarked = None


BUTTON_EMOJIS: Dict[str, tuple[str, str]] = {
    "server": ("🖥", "5282843764451195532"),
    "shield": ("🛡", "5251203410396458957"),
    "gear": ("⚙️", "5341715473882955310"),
    "chart": ("📊", "5231200819986047254"),
    "globe": ("🌐", "5447410659077661506"),
    "ban": ("⛔️", "5260293700088511294"),
    "lock": ("🔒", "5296369303661067030"),
    "green": ("🟢", "5416081784641168838"),
    "red": ("🔴", "5411225014148014586"),
    "info": ("ℹ️", "5334544901428229844"),
    "play": ("▶️", "5264919878082509254"),
    "refresh": ("🔄", "5375338737028841420"),
    "check": ("✔️", "5206607081334906820"),
    "checkbox": ("☑️", "5870972538443538290"),
    "cross": ("❌", "5210952531676504517"),
    "warn": ("⚠️", "5447644880824181073"),
    "fire": ("🔥", "5424972470023104089"),
    "bolt": ("⚡️", "5456140674028019486"),
    "hourglass": ("⏳", "5363826996314912469"),
    "link": ("🔗", "5271604874419647061"),
    "trash": ("🗑", "5445267414562389170"),
}

_CUSTOM_EMOJI_FALLBACKS: Dict[str, str] = {
    custom_id: fallback_char for fallback_char, custom_id in BUTTON_EMOJIS.values()
}

_runtime_custom_emoji_enabled: bool = True


def is_custom_emoji_enabled() -> bool:
    """Возвращает True, если разрешены и не отключены рантайм-фоллбэком кастомные эмодзи на кнопках."""
    if not _runtime_custom_emoji_enabled:
        return False
    try:
        from core.config import settings
        return bool(getattr(settings, "enable_custom_emoji_buttons", True))
    except Exception:
        return True


def disable_custom_emoji_runtime() -> None:
    """Отключает кастомные эмодзи до перезапуска после отклонения Telegram API (без Premium/Fragment)."""
    global _runtime_custom_emoji_enabled
    if _runtime_custom_emoji_enabled:
        _runtime_custom_emoji_enabled = False
        logging.warning("[UI] Custom button emojis rejected by Telegram API; falling back to standard Unicode emojis.")


def is_custom_emoji_error(exc: Exception) -> bool:
    """Определяет, связана ли ошибка Telegram API с запретом или невалидностью custom emoji."""
    msg = str(exc or "").upper()
    return any(
        marker in msg
        for marker in (
            "CUSTOM_EMOJI",
            "BUTTON_ICON",
            "ICON_CUSTOM_EMOJI",
            "USER_NOT_PREMIUM",
            "PREMIUM_ACCOUNT_REQUIRED",
            "TELEGRAM PREMIUM",
        )
    )


def _resolve_emoji(
    emoji_key: Optional[str],
    fallback_emoji: str,
    custom_emoji_id: Optional[str],
) -> tuple[str, Optional[str]]:
    if emoji_key and emoji_key in BUTTON_EMOJIS:
        fb, cid = BUTTON_EMOJIS[emoji_key]
        return (fallback_emoji or fb), (custom_emoji_id or cid)
    return fallback_emoji, custom_emoji_id


def build_rich_custom_emoji(
    emoji_key: Optional[str] = None,
    *,
    fallback_emoji: str = "",
    custom_emoji_id: Optional[str] = None,
    use_custom_emoji: Optional[bool] = None,
) -> Any:
    """Возвращает RichTextCustomEmoji при доступности или стандартный fallback-эмодзи."""
    fb_char, cid = _resolve_emoji(emoji_key, fallback_emoji, custom_emoji_id)
    use_custom = is_custom_emoji_enabled() if use_custom_emoji is None else bool(use_custom_emoji)
    if use_custom and cid and RichTextCustomEmoji is not None:
        return RichTextCustomEmoji(custom_emoji_id=cid, alternative_text=fb_char or " ")
    return fb_char


def _collapse_rich_text_list(items: List[Any]) -> Any:
    merged: List[Any] = []
    for item in items:
        if isinstance(item, str) and merged and isinstance(merged[-1], str):
            merged[-1] += item
        else:
            merged.append(item)
    if not merged:
        return ""
    if len(merged) == 1 and isinstance(merged[0], str):
        return merged[0]
    return merged


def strip_custom_emojis_from_rich_text(node: Any) -> Any:
    """Рекурсивно заменяет RichTextCustomEmoji на fallback-строку."""
    if RichTextCustomEmoji is not None and isinstance(node, RichTextCustomEmoji):
        return node.alternative_text or _CUSTOM_EMOJI_FALLBACKS.get(node.custom_emoji_id, "")
    if isinstance(node, list):
        return _collapse_rich_text_list([strip_custom_emojis_from_rich_text(item) for item in node])
    if HAS_RICH_API and hasattr(node, "text") and hasattr(node, "model_copy"):
        new_text = strip_custom_emojis_from_rich_text(node.text)
        if new_text != node.text:
            return node.model_copy(update={"text": new_text})
    return node


def _strip_rich_block(block: Any) -> Any:
    if block is None or not hasattr(block, "model_copy"):
        return block
    updates: Dict[str, Any] = {}
    if hasattr(block, "text"):
        updates["text"] = strip_custom_emojis_from_rich_text(block.text)
    if hasattr(block, "summary"):
        updates["summary"] = strip_custom_emojis_from_rich_text(block.summary)
    if hasattr(block, "blocks") and isinstance(block.blocks, list):
        updates["blocks"] = [_strip_rich_block(b) for b in block.blocks]
    if hasattr(block, "items") and isinstance(block.items, list):
        updates["items"] = [_strip_rich_block(it) for it in block.items]
    if hasattr(block, "caption") and block.caption is not None and hasattr(block.caption, "model_copy"):
        cap = block.caption
        cap_updates: Dict[str, Any] = {"text": strip_custom_emojis_from_rich_text(cap.text)}
        if getattr(cap, "credit", None) is not None:
            cap_updates["credit"] = strip_custom_emojis_from_rich_text(cap.credit)
        updates["caption"] = cap.model_copy(update=cap_updates)
    if hasattr(block, "cells") and isinstance(block.cells, list):
        new_cells = []
        for row in block.cells:
            new_row = []
            for cell in row:
                if getattr(cell, "text", None) is not None and hasattr(cell, "model_copy"):
                    new_text = _strip_cell_rich_text(cell.text)
                    new_row.append(cell.model_copy(update={"text": new_text}))
                else:
                    new_row.append(cell)
            new_cells.append(new_row)
        updates["cells"] = new_cells
    if hasattr(block, "buttons") and isinstance(block.buttons, list):
        updates["buttons"] = [_strip_rich_button(b) for b in block.buttons]
    return block.model_copy(update=updates) if updates else block


def _strip_rich_button(btn: Any) -> Any:
    if btn is None or not hasattr(btn, "model_copy"):
        return btn
    new_text = strip_custom_emojis_from_rich_text(btn.text)
    return btn.model_copy(update={"text": new_text})


def _strip_cell_rich_text(node: Any) -> Any:
    if RichTextButton is not None and isinstance(node, RichTextButton):
        return node.model_copy(update={"button": _strip_rich_button(node.button)})
    if isinstance(node, list):
        return _collapse_rich_text_list([_strip_cell_rich_text(item) for item in node])
    return strip_custom_emojis_from_rich_text(node)


def strip_custom_emojis_from_rich_message(rich_message: Any) -> Any:
    """Возвращает копию InputRichMessage без RichTextCustomEmoji (через alternative_text)."""
    if not HAS_RICH_API or InputRichMessage is None or not isinstance(rich_message, InputRichMessage):
        return rich_message
    if not rich_message.blocks:
        return rich_message
    return rich_message.model_copy(update={"blocks": [_strip_rich_block(b) for b in rich_message.blocks]})


def strip_custom_emojis_from_markup(reply_markup: Any) -> Any:
    """Возвращает копию InlineKeyboardMarkup/ReplyKeyboardMarkup без icon_custom_emoji_id, добавляя fallback-эмодзи."""
    if isinstance(reply_markup, InlineKeyboardMarkup):
        new_rows: List[List[InlineKeyboardButton]] = []
        for row in reply_markup.inline_keyboard:
            new_row: List[InlineKeyboardButton] = []
            for btn in row:
                cid = getattr(btn, "icon_custom_emoji_id", None)
                if cid:
                    fallback = _CUSTOM_EMOJI_FALLBACKS.get(cid, "")
                    new_text = btn.text
                    if fallback and not new_text.startswith(fallback):
                        new_text = f"{fallback} {new_text}".strip()
                    new_row.append(btn.model_copy(update={"text": new_text, "icon_custom_emoji_id": None}))
                else:
                    new_row.append(btn)
            new_rows.append(new_row)
        return InlineKeyboardMarkup(inline_keyboard=new_rows)
    if isinstance(reply_markup, ReplyKeyboardMarkup):
        new_kb: List[List[KeyboardButton]] = []
        for row in reply_markup.keyboard:
            new_row_kb: List[KeyboardButton] = []
            for btn in row:
                cid = getattr(btn, "icon_custom_emoji_id", None)
                if cid:
                    fallback = _CUSTOM_EMOJI_FALLBACKS.get(cid, "")
                    new_text = btn.text
                    if fallback and not new_text.startswith(fallback):
                        new_text = f"{fallback} {new_text}".strip()
                    new_row_kb.append(btn.model_copy(update={"text": new_text, "icon_custom_emoji_id": None}))
                else:
                    new_row_kb.append(btn)
            new_kb.append(new_row_kb)
        return reply_markup.model_copy(update={"keyboard": new_kb})
    return reply_markup


def _split_button_text_emoji(text: str, fb_char: str) -> tuple[str, str]:
    """Удаляет дублирующийся префикс эмодзи (учитывая U+FE0F) и возвращает (clean_text, bare_text)."""
    clean_text = text.strip()
    if not fb_char:
        return clean_text, clean_text
    base_fb = fb_char.rstrip("\ufe0f")
    if clean_text.startswith(fb_char):
        bare = clean_text[len(fb_char):].lstrip("\ufe0f\u200d ")
        return clean_text, bare
    if base_fb and clean_text.startswith(base_fb):
        bare = clean_text[len(base_fb):].lstrip("\ufe0f\u200d ")
        return clean_text, bare
    return clean_text, clean_text


def _prepare_icon_button_fields(
    text: str,
    model_cls: Any,
    *,
    emoji_key: Optional[str] = None,
    fallback_emoji: str = "",
    custom_emoji_id: Optional[str] = None,
    style: Optional[str] = None,
    use_custom_emoji: Optional[bool] = None,
    extra_kwargs: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Готовит поля text / icon_custom_emoji_id / style для KeyboardButton или InlineKeyboardButton."""
    fb_char, cid = _resolve_emoji(emoji_key, fallback_emoji, custom_emoji_id)
    use_custom = is_custom_emoji_enabled() if use_custom_emoji is None else bool(use_custom_emoji)
    fields = getattr(model_cls, "model_fields", {})
    btn_kwargs: Dict[str, Any] = dict(extra_kwargs or {})

    clean_text, bare_text = _split_button_text_emoji(text, fb_char)

    if use_custom and cid and "icon_custom_emoji_id" in fields:
        btn_kwargs["text"] = bare_text or clean_text
        btn_kwargs["icon_custom_emoji_id"] = cid
    else:
        btn_kwargs["text"] = f"{fb_char} {bare_text}".strip() if (fb_char and bare_text) else clean_text

    if style and "style" in fields:
        btn_kwargs["style"] = style
    return btn_kwargs


def build_reply_button(
    text: str,
    *,
    emoji_key: Optional[str] = None,
    fallback_emoji: str = "",
    custom_emoji_id: Optional[str] = None,
    style: Optional[str] = None,
    use_custom_emoji: Optional[bool] = None,
    **kwargs: Any,
) -> KeyboardButton:
    """Создаёт KeyboardButton с поддержкой Bot API 10.3 style и автофоллбэком кастомных эмодзи."""
    btn_kwargs = _prepare_icon_button_fields(
        text,
        KeyboardButton,
        emoji_key=emoji_key,
        fallback_emoji=fallback_emoji,
        custom_emoji_id=custom_emoji_id,
        style=style,
        use_custom_emoji=use_custom_emoji,
        extra_kwargs=kwargs,
    )
    return KeyboardButton(**btn_kwargs)


def build_inline_button(
    text: str,
    *,
    callback_data: Optional[str] = None,
    emoji_key: Optional[str] = None,
    fallback_emoji: str = "",
    custom_emoji_id: Optional[str] = None,
    style: Optional[str] = None,
    disabled: bool = False,
    use_custom_emoji: Optional[bool] = None,
    **kwargs: Any,
) -> InlineKeyboardButton:
    """Создаёт InlineKeyboardButton с поддержкой style, disabled и автофоллбэка кастомных эмодзи."""
    btn_kwargs = _prepare_icon_button_fields(
        text,
        InlineKeyboardButton,
        emoji_key=emoji_key,
        fallback_emoji=fallback_emoji,
        custom_emoji_id=custom_emoji_id,
        style=style,
        use_custom_emoji=use_custom_emoji,
        extra_kwargs=kwargs,
    )

    if disabled:
        if DisabledButton is not None and "disabled" in InlineKeyboardButton.model_fields:
            btn_kwargs["disabled"] = DisabledButton()
        else:
            btn_kwargs["callback_data"] = callback_data or "noop"
    elif callback_data is not None:
        btn_kwargs["callback_data"] = callback_data

    return InlineKeyboardButton(**btn_kwargs)


def build_copy_inline_button(
    text: str,
    copy_value: str,
    *,
    fallback_callback: Optional[str] = None,
    emoji_key: Optional[str] = None,
    fallback_emoji: str = "",
    style: Optional[str] = None,
) -> InlineKeyboardButton:
    """Создаёт InlineKeyboardButton с нативным CopyTextButton или fallback на callback_data."""
    if CopyTextButton is not None and "copy_text" in InlineKeyboardButton.model_fields:
        return build_inline_button(
            text,
            emoji_key=emoji_key,
            fallback_emoji=fallback_emoji,
            style=style,
            copy_text=CopyTextButton(text=str(copy_value)),
        )
    return build_inline_button(
        text,
        callback_data=fallback_callback or "noop",
        emoji_key=emoji_key,
        fallback_emoji=fallback_emoji,
        style=style,
    )


def build_rich_button(
    text: str,
    *,
    callback_data: Optional[str] = None,
    emoji_key: Optional[str] = None,
    fallback_emoji: str = "",
    custom_emoji_id: Optional[str] = None,
    style: Optional[str] = None,
    disabled: bool = False,
    use_custom_emoji: Optional[bool] = None,
    **kwargs: Any,
) -> Any:
    """Создаёт RichMessageButton с поддержкой RichTextCustomEmoji и DisabledButton."""
    if not HAS_RICH_BUTTONS_API or RichMessageButton is None:
        raise RuntimeError("RichMessageButton is not supported by installed aiogram")

    fb_char, cid = _resolve_emoji(emoji_key, fallback_emoji, custom_emoji_id)
    use_custom = is_custom_emoji_enabled() if use_custom_emoji is None else bool(use_custom_emoji)
    clean_text, bare_text = _split_button_text_emoji(text, fb_char)

    if use_custom and cid and RichTextCustomEmoji is not None:
        rich_text: Any = [
            RichTextCustomEmoji(custom_emoji_id=cid, alternative_text=fb_char or " "),
            f" {bare_text or clean_text}",
        ]
    elif fb_char and bare_text:
        rich_text = f"{fb_char} {bare_text}".strip()
    else:
        rich_text = clean_text

    btn_kwargs: Dict[str, Any] = {"text": rich_text, **kwargs}
    eff_style = None if (disabled and style == "link") else style
    if eff_style:
        btn_kwargs["style"] = eff_style

    if disabled:
        btn_kwargs["disabled"] = DisabledButton()
    elif callback_data is not None:
        btn_kwargs["callback_data"] = callback_data

    return RichMessageButton(**btn_kwargs)


def parse_to_rich_text(text: str) -> Any:
    """
    Парсит строку с HTML-тегами (<b>, <code>, <i>, <u>, <s>, <tg-spoiler>, <a href=...>)
    или Markdown-нотацией (**...**, `...`, *...*) в нативную структуру RichTextUnion.
    """
    if not text:
        return ""
    if not isinstance(text, str):
        return str(text)
    if not HAS_RICH_API:
        return text

    # Нормализуем markdown в HTML для единообразного токенизатора
    s = text
    # 1. `code` -> <code>code</code>
    s = re.sub(r'`([^`\n]+)`', r'<code>\1</code>', s)
    # 2. **bold** -> <b>bold</b>
    s = re.sub(r'\*\*([^*]+)\*\*', r'<b>\1</b>', s)
    # 3. *italic* -> <i>italic</i>
    s = re.sub(r'(?<!\*)\*([^*\n]+)\*(?!\*)', r'<i>\1</i>', s)

    # Регулярка для тегов
    tag_pattern = re.compile(r'<(/?[a-zA-Z0-9_-]+)(?:\s+href=["\']([^"\']+)["\'])?[^>]*>')
    
    tokens = []
    stack = []  # [(tag, attr, [children])]
    
    pos = 0
    for match in tag_pattern.finditer(s):
        start, end = match.span()
        if start > pos:
            plain = s[pos:start]
            if stack:
                stack[-1][2].append(plain)
            else:
                tokens.append(plain)
                
        tag_name = match.group(1).lower()
        href = match.group(2)
        
        if not tag_name.startswith('/'):
            # Open tag
            stack.append((tag_name, href, []))
        else:
            # Close tag
            closing = tag_name[1:]
            if stack and stack[-1][0] == closing:
                tag, attr, children = stack.pop()
                # Resolve children
                inner = children[0] if len(children) == 1 and isinstance(children[0], str) else children
                if isinstance(inner, list) and len(inner) == 1:
                    inner = inner[0]
                
                node = None
                if tag in ('b', 'strong'):
                    node = RichTextBold(text=inner)
                elif tag in ('code',):
                    node = RichTextCode(text=inner if isinstance(inner, str) else str(inner))
                elif tag in ('i', 'em'):
                    node = RichTextItalic(text=inner)
                elif tag in ('u', 'ins'):
                    node = RichTextUnderline(text=inner)
                elif tag in ('s', 'strike', 'del'):
                    node = RichTextStrikethrough(text=inner)
                elif tag in ('tg-spoiler', 'spoiler'):
                    node = RichTextSpoiler(text=inner)
                elif tag == 'a' and attr:
                    node = RichTextUrl(text=inner if isinstance(inner, str) else str(inner), url=attr)
                else:
                    node = inner

                if stack:
                    stack[-1][2].append(node)
                else:
                    tokens.append(node)
        pos = end

    if pos < len(s):
        plain = s[pos:]
        if stack:
            stack[-1][2].append(plain)
        else:
            tokens.append(plain)

    # Если остались незакрытые теги в стеке, объединяем всё
    while stack:
        tag, attr, children = stack.pop()
        inner = children[0] if len(children) == 1 else children
        if stack:
            stack[-1][2].extend(children)
        else:
            if isinstance(inner, list):
                tokens.extend(inner)
            else:
                tokens.append(inner)

    if not tokens:
        return ""
    if len(tokens) == 1 and isinstance(tokens[0], (str, RichTextBold, RichTextCode, RichTextItalic, RichTextUnderline, RichTextStrikethrough, RichTextSpoiler, RichTextUrl)):
        return tokens[0]
    return tokens


def _detect_code_language(code_text: str, explicit_lang: str = None) -> str:
    """Определяет язык подсветки для блока кода."""
    if explicit_lang:
        lang = explicit_lang.lower().strip()
        if lang in ('bash', 'sh', 'shell'):
            return 'bash'
        if lang in ('py', 'python'):
            return 'python'
        if lang in ('json', 'js', 'diff', 'sql', 'yaml', 'yml', 'html', 'xml', 'c', 'cpp', 'rust', 'go'):
            return lang
    
    # Автодетект по содержимому
    trimmed = code_text.strip()
    if trimmed.startswith('{') and trimmed.endswith('}'):
        return 'json'
    if trimmed.startswith('---') and '+++' in trimmed:
        return 'diff'
    if any(trimmed.startswith(x) for x in ('SRC=', 'DST=', 'Aug ', 'Sep ', 'Oct ', 'Nov ', 'Dec ', 'Jan ', 'Feb ', 'Mar ', 'Apr ', 'May ', 'Jun ', 'Jul ')):
        return 'bash'
    if 'iptables' in trimmed or 'systemctl' in trimmed or 'sshd' in trimmed:
        return 'bash'
    return 'bash'


def _parse_html_table(table_html: str) -> Optional[Any]:
    """Парсит HTML-таблицу <table>...</table> в InputRichBlockTable."""
    if not HAS_RICH_API or InputRichBlockTable is None:
        return None
        
    rows = re.findall(r'<tr\b[^>]*>(.*?)</tr>', table_html, flags=re.DOTALL | re.IGNORECASE)
    if not rows:
        return None
        
    table_cells = []
    tag_match = re.match(r'<table\b([^>]*)>', table_html.strip(), flags=re.IGNORECASE)
    table_attrs = (tag_match.group(1) if tag_match else table_html).lower()
    is_bordered = "bordered" in table_attrs or "border=" in table_attrs
    is_striped = "striped" in table_attrs
    is_compact = "compact" in table_attrs
    
    for r_html in rows:
        cells_match = re.findall(r'<t([dh])\b([^>]*)>(.*?)</t\1>', r_html, flags=re.DOTALL | re.IGNORECASE)
        if not cells_match:
            continue
            
        row_cells = []
        for tag_type, attrs, cell_content in cells_match:
            is_header = (tag_type.lower() == 'h')
            align_match = re.search(r'align=["\'](left|center|right)["\']', attrs, flags=re.IGNORECASE)
            align = align_match.group(1).lower() if align_match else ("center" if is_header else "left")
            
            colspan_match = re.search(r'colspan=["\'](\d+)["\']', attrs, flags=re.IGNORECASE)
            colspan = int(colspan_match.group(1)) if colspan_match else None
            
            rowspan_match = re.search(r'rowspan=["\'](\d+)["\']', attrs, flags=re.IGNORECASE)
            rowspan = int(rowspan_match.group(1)) if rowspan_match else None
            
            clean_text = cell_content.strip()
            clean_text = re.sub(r'</?(?:span|div|p)\b[^>]*>', '', clean_text)
            
            row_cells.append(
                RichBlockTableCell(
                    text=parse_to_rich_text(clean_text),
                    align=align,
                    valign="middle",
                    is_header=is_header,
                    colspan=colspan,
                    rowspan=rowspan
                )
            )
        if row_cells:

            table_cells.append(row_cells)
            
    if table_cells:
        tbl_kwargs: Dict[str, Any] = {
            "is_bordered": is_bordered,
            "is_striped": is_striped,
            "cells": table_cells,
        }
        if is_compact and "is_compact" in getattr(InputRichBlockTable, "model_fields", {}):
            tbl_kwargs["is_compact"] = True
        return InputRichBlockTable(**tbl_kwargs)
    return None


def build_rich_message(content: Any) -> Any:
    """
    Преобразует произвольный контент (InputRichMessage, список блоков, или строку Markdown/HTML)
    в полноценный валидный объект InputRichMessage с блоками.
    """
    if not HAS_RICH_API or InputRichMessage is None:
        return content
    if isinstance(content, InputRichMessage):
        return content
    if isinstance(content, list):
        return InputRichMessage(blocks=content)
    if not isinstance(content, str):
        content = str(content)

    blocks = []
    
    # 1. Извлекаем крупные структурные блоки: details, blockquote, table, pre
    structural_pattern = re.compile(
        r'(<details\b[^>]*>\s*<summary\b[^>]*>.*?</summary>.*?</details>)'
        r'|(<blockquote\b[^>]*>.*?</blockquote>)'
        r'|(<table\b[^>]*>.*?</table>)'
        r'|(<pre\b[^>]*>\s*<code\b[^>]*>.*?</code>\s*</pre>)',
        flags=re.DOTALL | re.IGNORECASE
    )
    
    segments = []
    last_idx = 0
    for m in structural_pattern.finditer(content):
        start, end = m.span()
        if start > last_idx:
            segments.append(('text', content[last_idx:start]))
            
        matched_str = m.group(0)
        if matched_str.lower().startswith('<details'):
            d_match = re.search(r'<details\b[^>]*>\s*<summary\b[^>]*>(.*?)</summary>(.*?)</details>', matched_str, flags=re.DOTALL | re.IGNORECASE)
            if d_match:
                segments.append(('details', d_match.group(1).strip(), d_match.group(2).strip()))
        elif matched_str.lower().startswith('<blockquote'):
            bq_match = re.search(r'<blockquote\b[^>]*>(.*?)</blockquote>', matched_str, flags=re.DOTALL | re.IGNORECASE)
            if bq_match:
                segments.append(('blockquote', bq_match.group(1).strip()))
        elif matched_str.lower().startswith('<table'):
            segments.append(('table', matched_str))
        elif matched_str.lower().startswith('<pre'):
            p_match = re.search(r'<pre\b[^>]*>\s*<code(?:\s+class=["\'](?:language-)?([a-zA-Z0-9_-]+)["\'])?[^>]*>(.*?)</code>\s*</pre>', matched_str, flags=re.DOTALL | re.IGNORECASE)
            if p_match:
                lang = _detect_code_language(p_match.group(2), p_match.group(1))
                segments.append(('code', p_match.group(2).strip(), lang))
        last_idx = end
        
    if last_idx < len(content):
        segments.append(('text', content[last_idx:]))

    for seg in segments:
        seg_type = seg[0]
        
        if seg_type == 'details':
            summary_raw = seg[1]
            body_raw = seg[2]
            
            code_m = re.search(r'<pre\b[^>]*>\s*<code(?:\s+class=["\'](?:language-)?([a-zA-Z0-9_-]+)["\'])?[^>]*>(.*?)</code>\s*</pre>', body_raw, flags=re.DOTALL | re.IGNORECASE)
            inner_blocks = []
            if code_m:
                lang = _detect_code_language(code_m.group(2), code_m.group(1))
                inner_blocks.append(InputRichBlockPreformatted(text=code_m.group(2).strip(), language=lang))
            else:
                md_code_m = re.search(r'```([a-zA-Z0-9_-]*)\n([\s\S]*?)```', body_raw)
                if md_code_m:
                    lang = _detect_code_language(md_code_m.group(2), md_code_m.group(1))
                    inner_blocks.append(InputRichBlockPreformatted(text=md_code_m.group(2).strip(), language=lang))
                else:
                    clean_body = re.sub(r'</?[a-zA-Z0-9_-]+[^>]*>', '', body_raw).strip()
                    if clean_body:
                        inner_blocks.append(InputRichBlockParagraph(text=parse_to_rich_text(clean_body)))
            
            if not inner_blocks:
                inner_blocks.append(InputRichBlockParagraph(text="..."))

            blocks.append(
                InputRichBlockDetails(
                    summary=parse_to_rich_text(summary_raw),
                    is_open=False,
                    blocks=inner_blocks
                )
            )
            continue

        elif seg_type == 'blockquote':
            raw_bq = re.sub(r'<br\s*/?>', '\n', seg[1], flags=re.IGNORECASE)
            clean_bq = re.sub(r'</?(?:p|div)\b[^>]*>', '', raw_bq, flags=re.IGNORECASE).strip()
            if clean_bq:
                p_block = InputRichBlockParagraph(text=parse_to_rich_text(clean_bq))
                if InputRichBlockBlockQuotation is not None:
                    blocks.append(InputRichBlockBlockQuotation(blocks=[p_block]))
                else:
                    blocks.append(p_block)
            continue

        elif seg_type == 'table':
            t_block = _parse_html_table(seg[1])
            if t_block:
                blocks.append(t_block)
            continue
            
        elif seg_type == 'code':
            blocks.append(InputRichBlockPreformatted(text=seg[1], language=seg[2]))
            continue

        # Обрабатываем обычный текстовый сегмент
        text_content = seg[1].strip()
        if not text_content:
            continue

        lines = text_content.split('\n')
        current_table_lines = []
        current_paragraph_lines = []
        current_quote_lines = []

        def flush_table():
            nonlocal current_table_lines
            if not current_table_lines:
                return
            table_cells = []
            header_processed = False
            for r_line in current_table_lines:
                r_trimmed = r_line.strip()
                if not (r_trimmed.startswith('|') and r_trimmed.endswith('|')):
                    continue
                parts = [p.strip() for p in r_trimmed.strip('|').split('|')]
                if any(p.startswith(':--') or p.startswith('---') or p.startswith(':-:') for p in parts):
                    header_processed = True
                    continue
                
                row_cells = []
                is_hdr = not header_processed and len(table_cells) == 0
                for c_idx, cell_text in enumerate(parts):
                    cell_is_header = is_hdr or (c_idx == 0 and len(parts) == 2)
                    row_cells.append(
                        RichBlockTableCell(
                            text=parse_to_rich_text(cell_text),
                            align="left",
                            valign="middle",
                            is_header=cell_is_header
                        )
                    )
                if row_cells:
                    table_cells.append(row_cells)
            
            if table_cells:
                blocks.append(
                    InputRichBlockTable(
                        is_bordered=True,
                        is_striped=True,
                        cells=table_cells
                    )
                )
            current_table_lines = []

        def flush_paragraph():
            nonlocal current_paragraph_lines
            if not current_paragraph_lines:
                return
            p_text = '\n'.join(current_paragraph_lines).strip()
            if p_text:
                blocks.append(InputRichBlockParagraph(text=parse_to_rich_text(p_text)))
            current_paragraph_lines = []

        def flush_quote():
            nonlocal current_quote_lines
            if not current_quote_lines:
                return
            q_text = '\n'.join(current_quote_lines).strip()
            if q_text:
                p_block = InputRichBlockParagraph(text=parse_to_rich_text(q_text))
                if InputRichBlockBlockQuotation is not None:
                    blocks.append(InputRichBlockBlockQuotation(blocks=[p_block]))
                else:
                    blocks.append(p_block)
            current_quote_lines = []

        i = 0
        while i < len(lines):
            line = lines[i]
            trimmed = line.strip()

            # 0. Markdown-цитата: > текст
            q_m = re.match(r'^>\s?(.*)$', trimmed)
            if q_m:
                flush_paragraph()
                flush_table()
                current_quote_lines.append(q_m.group(1))
                i += 1
                continue
            elif current_quote_lines:
                flush_quote()

            # 1. Заголовки: HTML (<h1>, <h2>, <h3>) или Markdown (# Title, ## Title)
            h_html = re.match(r'^<h([1-6])\b[^>]*>(.*?)</h\1>$', trimmed, flags=re.IGNORECASE)
            if h_html:
                flush_paragraph()
                flush_table()
                size = 1 if h_html.group(1) == '1' else (2 if h_html.group(1) in ('2', '3') else 3)
                blocks.append(InputRichBlockSectionHeading(text=parse_to_rich_text(h_html.group(2).strip()), size=size))
                i += 1
                continue

            h1_m = re.match(r'^#\s+(.+)$', trimmed)
            if h1_m:
                flush_paragraph()
                flush_table()
                blocks.append(InputRichBlockSectionHeading(text=parse_to_rich_text(h1_m.group(1).strip()), size=1))
                i += 1
                continue

            h2_m = re.match(r'^#{2,3}\s+(.+)$', trimmed)
            if h2_m:
                flush_paragraph()
                flush_table()
                blocks.append(InputRichBlockSectionHeading(text=parse_to_rich_text(h2_m.group(1).strip()), size=2))
                i += 1
                continue

            # 2. Разделитель: --- или ⎯⎯⎯⎯ или <hr> или ━━━━━━━━
            if re.match(r'^(?:---|⎯+|—+|━+|<hr\s*/?>)$', trimmed):
                flush_paragraph()
                flush_table()
                blocks.append(InputRichBlockDivider())
                i += 1
                continue

            # 2.5 Нативный подвал Sentinel: *Sentinel ...*
            footer_m = re.match(r'^\*(Sentinel [^*]+)\*$', trimmed)
            if footer_m and InputRichBlockFooter is not None:
                flush_paragraph()
                flush_table()
                blocks.append(InputRichBlockFooter(text=footer_m.group(1).strip()))
                i += 1
                continue

            # 3. Блок кода: ```lang ... ```
            if trimmed.startswith('```'):
                flush_paragraph()
                flush_table()
                lang_tag = trimmed[3:].strip()
                code_lines = []
                i += 1
                while i < len(lines) and not lines[i].strip().startswith('```'):
                    code_lines.append(lines[i])
                    i += 1
                if i < len(lines) and lines[i].strip().startswith('```'):
                    i += 1
                code_str = '\n'.join(code_lines)
                lang = _detect_code_language(code_str, lang_tag)
                blocks.append(InputRichBlockPreformatted(text=code_str, language=lang))
                continue

            # 4. Таблица Markdown: | Col1 | Col2 |
            if trimmed.startswith('|') and trimmed.endswith('|'):
                flush_paragraph()
                current_table_lines.append(trimmed)
                i += 1
                continue
            else:
                if current_table_lines:
                    flush_table()

            # 5. Пустые строки
            if not trimmed:
                if current_paragraph_lines:
                    flush_paragraph()
                i += 1
                continue

            # 6. Обычные строки параграфа
            current_paragraph_lines.append(line)
            i += 1

        flush_paragraph()
        flush_quote()
        flush_table()

    if not blocks:
        blocks.append(InputRichBlockParagraph(text=parse_to_rich_text(content)))

    return InputRichMessage(blocks=blocks)

