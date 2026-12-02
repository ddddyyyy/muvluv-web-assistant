"""Extend the Windows client area through the caption while keeping native resize borders."""

import ctypes
from ctypes import wintypes

from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QTabBar


def refresh_frame(window):
    # Qt's initial non-client calculation happens before the QWidget gets its HWND.
    ctypes.windll.user32.SetWindowPos(wintypes.HWND(int(window.winId())), None, 0, 0, 0, 0,
                                     0x0020 | 0x0010 | 0x0004 | 0x0002 | 0x0001)


def caption_event(window, message):
    msg = wintypes.MSG.from_address(int(message))
    if msg.message == 0x0083 and msg.wParam:  # WM_NCCALCSIZE
        # The first RECT in NCCALCSIZE_PARAMS is the proposed window rectangle.
        rect = wintypes.RECT.from_address(msg.lParam)
        top, left = rect.top, rect.left
        ctypes.windll.user32.DefWindowProcW(
            wintypes.HWND(msg.hWnd), msg.message, wintypes.WPARAM(msg.wParam), wintypes.LPARAM(msg.lParam))
        # When maximized, the invisible resize border extends beyond the work area.
        rect.top = top + (rect.left - left if ctypes.windll.user32.IsZoomed(wintypes.HWND(msg.hWnd)) else 0)
        return True, 0
    if msg.message == 0x0084 and hasattr(window, "title_bar"):  # WM_NCHITTEST
        point = wintypes.POINT(ctypes.c_short(msg.lParam).value, ctypes.c_short(msg.lParam >> 16).value)
        ctypes.windll.user32.ScreenToClient(wintypes.HWND(msg.hWnd), ctypes.byref(point))
        ratio = window.devicePixelRatioF()
        pos = QPoint(int(point.x // ratio), int(point.y // ratio))
        if window.rect().contains(pos):
            if pos.y() < 5 and not window.isMaximized():
                if pos.x() < 8:
                    return True, 13  # HTTOPLEFT
                if pos.x() >= window.width() - 8:
                    return True, 14  # HTTOPRIGHT
                return True, 12  # HTTOP
            child = window.childAt(pos)
            if window.title_bar.geometry().contains(pos):
                if child in (window.title_bar, window.preset_panel, window.title_avatar):
                    return True, 2  # HTCAPTION: OS handles dragging, double-click and snap.
                if isinstance(child, QTabBar) and child.tabAt(child.mapFrom(window, pos)) < 0:
                    return True, 2
            return True, 1  # HTCLIENT: let Qt dispatch clicks to the controls.
    return None
