# bot/handlers/keyboards.py
import html
from typing import Any, Optional

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, ReplyKeyboardMarkup

from core.config import settings
from core.messages.keyboards import (
    get_button_text,
    get_help_text,
    get_main_menu_hosts_summary,
    get_main_menu_text,
)
from core.navigation import (
    build_rich_breadcrumbs,
    build_rich_nav_row,
    is_rich_dashboard_supported,
)
from core.rich import (
    InputRichBlockButtons,
    InputRichBlockSectionHeading,
    InputRichBlockTable,
    InputRichMessage,
    RichBlockTableCell,
    RichTextBold,
    RichTextButton,
    build_inline_button,
    build_reply_button,
    build_rich_button,
    build_rich_message,
)


def _cell(text: Any, *, align: str = "left", is_header: Optional[bool] = None) -> Any:
    """Создаёт RichBlockTableCell с обязательными полями выравнивания aiogram."""
    kwargs: dict[str, Any] = {"text": text, "align": align, "valign": "middle"}
    if is_header is not None:
        kwargs["is_header"] = is_header
    return RichBlockTableCell(**kwargs)


def _link_node(label_key: str, callback_data: str, *, emoji_key: Optional[str] = None) -> Any:
    """Создаёт встроенную в ячейку Rich-таблицы кнопку-ссылку."""
    return RichTextButton(
        button=build_rich_button(
            get_button_text(label_key),
            callback_data=callback_data,
            style="link",
            emoji_key=emoji_key,
        )
    )


def build_main_menu_rich_message() -> Optional[Any]:
    """Строит главное меню в формате Варианта 2 (Rich Dashboard: таблица разделов + InputRichBlockButtons)."""
    if not is_rich_dashboard_supported():
        return None

    network_nodes: list[Any] = []
    if settings.router_monitor_enable:
        network_nodes.append(_link_node("menu_link_router", "r_list", emoji_key="globe"))
        network_nodes.append(" · ")
    network_nodes.append(_link_node("menu_link_vpn_history", "vpn_history_select"))

    sections_rows = [
        [
            _cell(RichTextBold(text=get_button_text("menu_col_section")), is_header=True),
            _cell(RichTextBold(text=get_button_text("menu_col_action")), is_header=True),
        ],
        [
            _cell(RichTextBold(text=get_button_text("menu_cat_virt"))),
            _cell(_link_node("menu_link_proxmox", "proxmox_main", emoji_key="server")),
        ],
        [
            _cell(RichTextBold(text=get_button_text("menu_cat_auto"))),
            _cell(_link_node("menu_link_ansible", "ansible_main", emoji_key="gear")),
        ],
        [
            _cell(RichTextBold(text=get_button_text("menu_cat_ips"))),
            _cell(_link_node("menu_link_spectre", "spectre_list", emoji_key="shield")),
        ],
        [
            _cell(RichTextBold(text=get_button_text("menu_cat_access"))),
            _cell(
                [
                    _link_node("menu_link_bans", "ban_center_main", emoji_key="ban"),
                    " · ",
                    _link_node("menu_link_whitelist", "whitelist_main", emoji_key="lock"),
                ]
            ),
        ],
        [
            _cell(RichTextBold(text=get_button_text("menu_cat_network"))),
            _cell(network_nodes[0] if len(network_nodes) == 1 else network_nodes),
        ],
    ]

    summary_hosts = html.unescape(get_main_menu_hosts_summary())
    blocks = [
        InputRichBlockSectionHeading(text=get_button_text("menu_heading"), size=4),
        InputRichBlockTable(
            is_bordered=True,
            is_compact=True,
            cells=[
                [
                    _cell(get_button_text("menu_protection_badge")),
                    _cell(summary_hosts),
                ]
            ],
        ),
        InputRichBlockTable(
            is_bordered=True,
            is_striped=True,
            is_compact=True,
            cells=sections_rows,
        ),
        InputRichBlockButtons(
            align="center",
            buttons=[
                build_rich_button(
                    get_button_text("btn_status"),
                    callback_data="status_check",
                    style="success",
                    emoji_key="chart",
                ),
                build_rich_button(
                    get_button_text("btn_help"),
                    callback_data="help_info",
                    emoji_key="info",
                ),
                build_rich_button(
                    get_button_text("nav_btn_refresh_short"),
                    callback_data="main_menu",
                    emoji_key="refresh",
                ),
            ],
        ),
    ]
    return InputRichMessage(blocks=blocks)


def build_help_rich_message() -> Optional[Any]:
    """Строит экран справки с хлебными крошками и Rich-навигацией."""
    if not is_rich_dashboard_supported():
        return None
    parsed = build_rich_message(get_help_text())
    blocks = list(getattr(parsed, "blocks", []) or [])
    crumb = build_rich_breadcrumbs(
        [
            (get_button_text("nav_crumb_menu"), "main_menu"),
            (get_button_text("nav_crumb_help"), None),
        ]
    )
    nav_row = build_rich_nav_row(include_menu=True, menu_style="primary")
    full_blocks = ([crumb] if crumb is not None else []) + blocks + [nav_row]
    return InputRichMessage(blocks=full_blocks)


def get_main_menu_keyboard() -> InlineKeyboardMarkup:
    """Классический fallback главного меню (компактная 2-колоночная сетка со стилями Bot API 10.3)."""
    buttons: list[list[InlineKeyboardButton]] = [
        [
            build_inline_button(get_button_text("btn_proxmox"), callback_data="proxmox_main", style="primary", emoji_key="server"),
            build_inline_button(get_button_text("btn_spectre"), callback_data="spectre_list", style="primary", emoji_key="shield"),
        ],
        [
            build_inline_button(get_button_text("btn_ansible"), callback_data="ansible_main", emoji_key="gear"),
            build_inline_button(get_button_text("btn_router_clients"), callback_data="r_list", emoji_key="globe")
            if settings.router_monitor_enable
            else build_inline_button(get_button_text("btn_vpn_history"), callback_data="vpn_history_select"),
        ],
        [
            build_inline_button(get_button_text("btn_ban_center"), callback_data="ban_center_main", emoji_key="ban"),
            build_inline_button(get_button_text("btn_whitelist"), callback_data="whitelist_main", emoji_key="lock"),
        ],
    ]
    if settings.router_monitor_enable:
        buttons.append([
            build_inline_button(get_button_text("btn_vpn_history"), callback_data="vpn_history_select"),
        ])
    buttons.append(
        [
            build_inline_button(get_button_text("btn_status"), callback_data="status_check", style="success", emoji_key="chart"),
            build_inline_button(get_button_text("btn_help"), callback_data="help_info", emoji_key="info"),
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_persistent_reply_keyboard(*, styled: bool = True) -> ReplyKeyboardMarkup:
    """Постоянная нижняя Reply-клавиатура со стилями Bot API 10.3 и автофоллбэком."""
    if not styled:
        buttons = [
            [
                KeyboardButton(text=get_button_text("reply_control_panel")),
                KeyboardButton(text=get_button_text("reply_system_status")),
            ],
            [
                KeyboardButton(text=get_button_text("reply_help")),
            ],
        ]
        return ReplyKeyboardMarkup(keyboard=buttons, resize_keyboard=True, is_persistent=True)

    buttons = [
        [
            build_reply_button(get_button_text("reply_control_panel"), style="primary", emoji_key="shield"),
            build_reply_button(get_button_text("reply_system_status"), style="success", emoji_key="chart"),
        ],
        [
            build_reply_button(get_button_text("reply_help"), emoji_key="info"),
        ],
    ]
    return ReplyKeyboardMarkup(keyboard=buttons, resize_keyboard=True, is_persistent=True)
