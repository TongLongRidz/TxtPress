"""Windows top-level application window enumeration for targeted audio capture."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import os
import sys
from typing import List

import psutil

from txtpress.models import WindowInfo

MEETING_PROCESS_HINTS = {
    "zoom.exe",
    "caphost.exe",
    "ms-teams.exe",
    "teams.exe",
    "ciscoCollabHost.exe".lower(),
    "webexmta.exe",
    "atmgr.exe",
    "ptoneclk.exe",
    "discord.exe",
    "slack.exe",
    "skype.exe",
    "vlc.exe",
    "potplayermini64.exe",
}

MEETING_TITLE_HINTS = (
    "zoom",
    "google meet",
    "meet -",
    "meet.google.com",
    "microsoft teams",
    "webex",
    "cisco",
    "discord",
    "slack",
    "huddle",
    "meeting",
    "call",
)

IGNORED_PROCESSES = {
    "textinputhost.exe",
    "applicationframehost.exe",
    "shellexperiencehost.exe",
    "startmenuexperiencehost.exe",
    "searchhost.exe",
    "systemsettings.exe",
    "lockapp.exe",
}


def list_capturable_windows() -> List[WindowInfo]:
    """Return visible top-level windows with titles, prioritizing meeting apps."""
    if sys.platform != "win32":
        return []

    user32 = ctypes.windll.user32
    dwmapi = ctypes.windll.dwmapi

    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    current_pid = os.getpid()
    windows: List[WindowInfo] = []
    seen_pid_titles: set[tuple[int, str]] = set()

    DWMWA_CLOAKED = 14

    def _is_cloaked(hwnd: int) -> bool:
        cloaked = ctypes.c_int(0)
        res = dwmapi.DwmGetWindowAttribute(
            wintypes.HWND(hwnd),
            ctypes.c_uint(DWMWA_CLOAKED),
            ctypes.byref(cloaked),
            ctypes.sizeof(cloaked),
        )
        return res == 0 and cloaked.value != 0

    def _callback(hwnd: int, _lparam: int) -> bool:
        if not user32.IsWindowVisible(hwnd):
            return True
        if _is_cloaked(hwnd):
            return True

        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True

        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value.strip()
        if not title:
            return True

        pid = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        pid_val = int(pid.value)
        if pid_val == 0 or pid_val == current_pid:
            return True

        key = (pid_val, title)
        if key in seen_pid_titles:
            return True
        seen_pid_titles.add(key)

        try:
            proc_name = psutil.Process(pid_val).name()
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            return True

        proc_lower = proc_name.lower()
        if proc_lower in IGNORED_PROCESSES:
            return True

        title_lower = title.lower()
        is_meeting = proc_lower in MEETING_PROCESS_HINTS or any(
            hint in title_lower for hint in MEETING_TITLE_HINTS
        )

        windows.append(
            WindowInfo(
                hwnd=int(hwnd),
                pid=pid_val,
                title=title,
                process_name=proc_name,
                is_meeting_app=is_meeting,
            )
        )
        return True

    user32.EnumWindows(WNDENUMPROC(_callback), 0)

    # Sort: meeting apps first, then alphabetically by process name & title
    windows.sort(key=lambda w: (0 if w.is_meeting_app else 1, w.process_name.lower(), w.title.lower()))
    return windows


def is_process_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        p = psutil.Process(pid)
        return p.is_running() and p.status() != psutil.STATUS_ZOMBIE
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        return False
