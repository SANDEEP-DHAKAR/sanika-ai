"""Small helpers for the Windows taskbar and windows."""

import ctypes
import os
import sys
from ctypes import wintypes

APP_ID = "Sandeep.SanikaAI"
SW_RESTORE = 9


def set_app_id() -> None:
    """Gives Sanika her own taskbar button and icon instead of Python's."""
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)


def show_window_of(process_id: int, title: str) -> bool:
    """Bring another process's window to the front. Returns False if it has none."""
    user32 = ctypes.WinDLL("user32")
    found: list[int] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def check(window, _):
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(wintypes.HWND(window), ctypes.byref(owner))
        if owner.value == process_id and user32.IsWindowVisible(wintypes.HWND(window)):
            text = ctypes.create_unicode_buffer(256)
            user32.GetWindowTextW(wintypes.HWND(window), text, 256)
            if text.value == title:
                found.append(window)
        return True

    user32.EnumWindows(check, 0)
    if not found:
        return False
    window = wintypes.HWND(found[0])
    if user32.IsIconic(window):
        user32.ShowWindow(window, SW_RESTORE)
    user32.SetForegroundWindow(window)
    return True


def blend_title_bar(window: int, background: str, text: str) -> None:
    """Give the Windows 11 title bar the colours of the app. Colours are #RRGGBB."""
    if sys.platform != "win32" or os.environ.get("QT_QPA_PLATFORM") == "offscreen":
        return
    for attribute, value in ((35, background), (36, text)):  # DWMWA_CAPTION_COLOR, _TEXT_COLOR
        number = ctypes.c_int(int(value[5:7] + value[3:5] + value[1:3], 16))
        # Older Windows versions return an error, and keep their own colours.
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(window), attribute, ctypes.byref(number), ctypes.sizeof(number))
