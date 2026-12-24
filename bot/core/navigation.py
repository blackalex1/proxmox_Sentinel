# bot/core/navigation.py
"""Единые строители навигации (Rich-блоки Bot API 10.3 + компактные InlineKeyboardMarkup-ряды)."""

from typing import Any, Callable, List, Optional, Sequence, Tuple

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from core.messages.keyboards import get_button_text
from core.rich import (
    HAS_RICH_API,
    HAS_RICH_BUTTONS_API,
    InputRichBlockButtons,
    InputRichBlockParagraph,
    RichTextCode,
    build_inline_button,
    build_rich_button,
)


def is_rich_dashboard_supported() -> bool:
    """Возвращает True, если установлены Rich-блоки и интерактивные Rich-кнопки Bot API 10.3."""
    return bool(HAS_RICH_API and HAS_RICH_BUTTONS_API and InputRichBlockButtons is not None)


def build_rich_breadcrumbs(
    crumbs: Sequence[Tuple[str, Optional[str]]],
    *,
    clickable: bool = True,
) -> Any:
    """Строит блок хлебных крошек (кликабельные InputRichBlockButtons или кодовый InputRichBlockParagraph)."""
    items = [(label, cb) for label, cb in crumbs if label]
    if not items:
        return None

    if clickable and is_rich_dashboard_supported():
        buttons = []
        last_idx = len(items) - 1
        for idx, (label, cb) in enumerate(items):
            if idx < last_idx and cb:
                buttons.append(build_rich_button(label, callback_data=cb, style="link"))
            else:
                buttons.append(build_rich_button(label, disabled=True))
        if buttons:
            return InputRichBlockButtons(align="left", buttons=buttons[:8])

    trail = " › ".join(label for label, _ in items)
    if HAS_RICH_API and InputRichBlockParagraph is not None:
        return InputRichBlockParagraph(text=RichTextCode(text=trail))
    return trail


def build_rich_nav_row(
    *,
    refresh_cb: Optional[str] = None,
    refresh_text: Optional[str] = None,
    back_cb: Optional[str] = None,
    back_text: Optional[str] = None,
    include_menu: bool = True,
    menu_cb: str = "main_menu",
    menu_text: Optional[str] = None,
    menu_style: Optional[str] = "primary",
    extra_buttons: Optional[Sequence[Any]] = None,
    align: str = "center",
) -> Any:
    """Строит единый компактный ряд навигации InputRichBlockButtons ([Обновить] [Назад] [В меню])."""
    if not is_rich_dashboard_supported():
        raise RuntimeError("InputRichBlockButtons is not supported")

    buttons: List[Any] = list(extra_buttons or [])
    if refresh_cb:
        buttons.append(
            build_rich_button(
                refresh_text or get_button_text("nav_btn_refresh_short"),
                callback_data=refresh_cb,
                emoji_key="refresh",
            )
        )
    if back_cb and back_cb != menu_cb:
        buttons.append(
            build_rich_button(
                back_text or get_button_text("nav_btn_back_short"),
                callback_data=back_cb,
            )
        )
    if include_menu:
        buttons.append(
            build_rich_button(
                menu_text or get_button_text("nav_btn_menu_short"),
                callback_data=menu_cb,
                style=menu_style,
            )
        )
    return InputRichBlockButtons(align=align, buttons=buttons[:8])


def build_rich_pagination_block(
    current_page: int,
    total_pages: int,
    make_cb: Callable[[int], str],
    *,
    page_label: str,
    prev_label: Optional[str] = None,
    next_label: Optional[str] = None,
    align: str = "center",
) -> Any:
    """Строит блок пагинации InputRichBlockButtons с DisabledButton на границах и текущем номере страницы."""
    if not is_rich_dashboard_supported():
        raise RuntimeError("InputRichBlockButtons is not supported")

    total = max(1, int(total_pages))
    page = max(0, min(total - 1, int(current_page)))
    buttons = [
        build_rich_button(
            prev_label or "◀️",
            callback_data=make_cb(page - 1) if page > 0 else None,
            disabled=(page <= 0),
        ),
        build_rich_button(page_label, disabled=True),
        build_rich_button(
            next_label or "▶️",
            callback_data=make_cb(page + 1) if page < total - 1 else None,
            disabled=(page >= total - 1),
        ),
    ]
    return InputRichBlockButtons(align=align, buttons=buttons)


def build_inline_nav_rows(
    *,
    refresh_cb: Optional[str] = None,
    refresh_text: Optional[str] = None,
    refresh_style: Optional[str] = None,
    back_cb: Optional[str] = None,
    back_text: Optional[str] = None,
    include_menu: bool = True,
    menu_cb: str = "main_menu",
    menu_text: Optional[str] = None,
    menu_style: Optional[str] = None,
) -> List[List[InlineKeyboardButton]]:
    """Формирует компактный 1-рядный блок навигации [Обновить | Назад | В меню] для InlineKeyboardMarkup."""
    row: List[InlineKeyboardButton] = []
    if refresh_cb:
        row.append(
            build_inline_button(
                refresh_text or get_button_text("nav_btn_refresh_short"),
                callback_data=refresh_cb,
                emoji_key="refresh",
                style=refresh_style,
            )
        )
    if back_cb and back_cb != menu_cb:
        row.append(
            build_inline_button(
                back_text or get_button_text("nav_btn_back_short"),
                callback_data=back_cb,
            )
        )
    if include_menu:
        row.append(
            build_inline_button(
                menu_text or get_button_text("btn_back_to_menu"),
                callback_data=menu_cb,
                style=menu_style,
            )
        )
    return [row] if row else []


def build_inline_nav_markup(**kwargs: Any) -> InlineKeyboardMarkup:
    """Обёртка над build_inline_nav_rows, возвращающая готовый InlineKeyboardMarkup."""
    return InlineKeyboardMarkup(inline_keyboard=build_inline_nav_rows(**kwargs))


def build_inline_pagination_row(
    current_page: int,
    total_pages: int,
    make_cb: Callable[[int], str],
    *,
    page_label: str,
    prev_label: str,
    next_label: str,
) -> List[InlineKeyboardButton]:
    """Строит ряд inline-пагинации с DisabledButton для неактивных краёв и индикатора страницы."""
    total = max(1, int(total_pages))
    page = max(0, min(total - 1, int(current_page)))
    return [
        build_inline_button(
            prev_label,
            callback_data=make_cb(page - 1) if page > 0 else None,
            disabled=(page <= 0),
        ),
        build_inline_button(page_label, disabled=True),
        build_inline_button(
            next_label,
            callback_data=make_cb(page + 1) if page < total - 1 else None,
            disabled=(page >= total - 1),
        ),
    ]
