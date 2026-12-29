"""Exclude the app window from screen capture on Windows."""

from __future__ import annotations

import sys
from typing import Optional

WDA_NONE = 0x00000000
WDA_EXCLUDEFROMCAPTURE = 0x00000011


def is_supported() -> bool:
    return sys.platform == "win32" and sys.getwindowsversion().build >= 19041


def set_exclude_from_capture(hwnd: int, exclude: bool) -> tuple[bool, Optional[str]]:
    """
    Apply or clear WDA_EXCLUDEFROMCAPTURE on a top-level window.

    Returns (success, error_message).
    Only works for windows owned by the current process (Windows 10 2004+).
    """
    if not is_supported():
        return False, "Requires Windows 10 version 2004 or later"

    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
    user32.SetWindowDisplayAffinity.restype = wintypes.BOOL

    affinity = WDA_EXCLUDEFROMCAPTURE if exclude else WDA_NONE
    ok = user32.SetWindowDisplayAffinity(wintypes.HWND(hwnd), affinity)
    if not ok:
        err = ctypes.get_last_error()
        return False, f"SetWindowDisplayAffinity failed (error {err})"
    return True, None