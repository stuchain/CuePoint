"""The engine's threads and the computer's memory, for a report that needs them (PYTHON-1Q).

A request thread that could not start ("can't start new thread") is either too many threads
in the engine or a computer short of memory (or one just woken from sleep). The report says
which: how many threads run, under which names, and how much memory the computer has free.

Standard library only (no ``psutil`` in the packaged engine); a figure that cannot be read is
left out. Never raises.
"""

from __future__ import annotations

import os
import sys
import threading
from collections import Counter
from typing import Any, Callable, Dict, Optional, Tuple

#: How many thread-name groups the report lists, largest first.
TOP_THREAD_GROUPS = 8

MB = 1024 * 1024


def _thread_group(name: str) -> str:
    """``Thread-12 (process_request_thread)`` and ``Thread-13 (...)`` count as one group."""
    if name.startswith("Thread-") and " (" in name:
        return name[name.index(" (") + 2 : -1] if name.endswith(")") else name
    head = name.rstrip("0123456789").rstrip("-_ ")
    return head or name


def thread_picture(threads: Optional[list] = None) -> Dict[str, Any]:
    """The number of threads and the largest name groups."""
    live = threads if threads is not None else threading.enumerate()
    groups = Counter(_thread_group(t.name) for t in live)
    return {
        "thread_count": len(live),
        "thread_groups": ", ".join(
            f"{name} x{count}" for name, count in groups.most_common(TOP_THREAD_GROUPS)
        ),
    }


def _windows_memory() -> Optional[Tuple[int, int]]:
    import ctypes
    from ctypes import wintypes

    class MEMORYSTATUSEX(ctypes.Structure):
        _fields_ = [
            ("dwLength", wintypes.DWORD),
            ("dwMemoryLoad", wintypes.DWORD),
            ("ullTotalPhys", ctypes.c_ulonglong),
            ("ullAvailPhys", ctypes.c_ulonglong),
            ("ullTotalPageFile", ctypes.c_ulonglong),
            ("ullAvailPageFile", ctypes.c_ulonglong),
            ("ullTotalVirtual", ctypes.c_ulonglong),
            ("ullAvailVirtual", ctypes.c_ulonglong),
            ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
        ]

    status = MEMORYSTATUSEX()
    status.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):  # type: ignore[attr-defined]
        return None
    return int(status.ullTotalPhys), int(status.ullAvailPhys)


def _posix_memory() -> Optional[Tuple[int, int]]:
    page = os.sysconf("SC_PAGE_SIZE")
    total = os.sysconf("SC_PHYS_PAGES") * page
    free = os.sysconf("SC_AVPHYS_PAGES") * page
    return int(total), int(free)


def system_memory() -> Optional[Tuple[int, int]]:
    """(total, free) bytes of physical memory, or None. macOS has no free-page count here."""
    try:
        if sys.platform == "win32":
            return _windows_memory()
        if sys.platform.startswith("linux"):
            return _posix_memory()
    except Exception:
        return None
    return None


def resource_picture(
    *,
    threads: Optional[list] = None,
    memory: Callable[[], Optional[Tuple[int, int]]] = system_memory,
) -> Dict[str, Any]:
    """Threads and memory as report extra data. Never raises."""
    picture: Dict[str, Any] = {}
    try:
        picture.update(thread_picture(threads))
    except Exception:
        pass
    try:
        found = memory()
    except Exception:
        found = None
    if found is not None:
        total, free = found
        picture["system_total_mb"] = round(total / MB)
        picture["system_free_mb"] = round(free / MB)
    return picture
