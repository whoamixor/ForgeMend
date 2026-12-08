"""Inline keyboards. Callback pattern: menu:codegen|keys|apk|status|help|main."""
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from bot import strings, ui


def _btn(icon: str, label: str, data: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=f"{icon} {label}", callback_data=data)


def back_button() -> InlineKeyboardButton:
    return _btn(ui.I_BACK, strings.B_BACK, "menu:main")


def main_menu() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.row(_btn(ui.I_FAST, strings.B_CODEGEN, "menu:codegen"), _btn(ui.I_KEY, strings.B_KEYS, "menu:keys"))
    kb.row(_btn(ui.I_PKG, strings.B_APK, "menu:apk"), _btn(ui.I_STAT, strings.B_STATUS, "menu:status"))
    kb.row(_btn(ui.I_HELP, strings.B_HELP, "menu:help"))
    return kb.as_markup()


def with_back(rows: list[list[InlineKeyboardButton]] | None = None) -> InlineKeyboardMarkup:
    """Any sub-screen keyboard plus the Back button returning to the menu."""
    return InlineKeyboardMarkup(inline_keyboard=[*(rows or []), [back_button()]])


def codegen_menu() -> InlineKeyboardMarkup:
    return with_back([[_btn(ui.I_NEW, strings.B_NEW_REQUEST, "wf:new")]])


def keys_menu(keys: list[str] | None = None) -> InlineKeyboardMarkup:
    rows = []
    row: list[InlineKeyboardButton] = []
    for k in keys or []:
        row.append(InlineKeyboardButton(text=k, callback_data=f"key:set:{k}"))
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    return with_back(rows)


def apk_menu() -> InlineKeyboardMarkup:
    return with_back([[_btn(ui.I_GEAR, strings.B_SETTINGS, "settings")]])


def status_menu() -> InlineKeyboardMarkup:
    return with_back([[_btn(ui.I_REFRESH, "Refresh", "menu:status")]])


def result_menu(show_build: bool = False) -> InlineKeyboardMarkup:
    rows = [[_btn(ui.I_LIST, strings.B_GET_FILE, "get_file"), _btn(ui.I_REFRESH, strings.B_REGEN, "regen")],
            [_btn(ui.I_GEAR, strings.B_REFINE, "refine"), _btn(ui.I_NEW, strings.B_NEW_REQUEST, "wf:new")]]
    if show_build:
        rows.append([_btn(ui.I_BUILD, strings.B_BUILD_APK, "build_last_code")])
    return with_back(rows)
