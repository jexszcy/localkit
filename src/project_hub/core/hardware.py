"""Live hardware readings from Windows (CPU, memory, drives, processes) with stdlib only."""

from __future__ import annotations

import ctypes
import os
import platform
import shutil
import sys
from ctypes import wintypes
from dataclasses import dataclass

from .optimizer import fixed_drives

TOP_PROCESSES = 7


@dataclass(frozen=True)
class DiskUsage:
    name: str
    total: int
    free: int

    @property
    def percent(self) -> float:
        return 100.0 * (self.total - self.free) / self.total if self.total else 0.0


@dataclass(frozen=True)
class ProcessUsage:
    name: str
    memory: int


@dataclass(frozen=True)
class Snapshot:
    cpu_percent: float
    ram_percent: float
    ram_used: int
    ram_total: int
    commit_percent: float
    commit_used: int
    commit_total: int
    disks: tuple[DiskUsage, ...]
    processes: tuple[ProcessUsage, ...]
    process_count: int
    uptime_seconds: int


@dataclass(frozen=True)
class SystemInfo:
    cpu_name: str
    cores: int
    os_name: str
    hostname: str


class _MemoryStatusEx(ctypes.Structure):
    _fields_ = [
        ("length", wintypes.DWORD),
        ("load", wintypes.DWORD),
        ("total_physical", ctypes.c_ulonglong),
        ("available_physical", ctypes.c_ulonglong),
        ("total_pagefile", ctypes.c_ulonglong),
        ("available_pagefile", ctypes.c_ulonglong),
        ("total_virtual", ctypes.c_ulonglong),
        ("available_virtual", ctypes.c_ulonglong),
        ("available_extended_virtual", ctypes.c_ulonglong),
    ]


class _ProcessMemoryCounters(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("page_faults", wintypes.DWORD),
        ("peak_working_set", ctypes.c_size_t),
        ("working_set", ctypes.c_size_t),
        ("quota_peak_paged", ctypes.c_size_t),
        ("quota_paged", ctypes.c_size_t),
        ("quota_peak_nonpaged", ctypes.c_size_t),
        ("quota_nonpaged", ctypes.c_size_t),
        ("pagefile", ctypes.c_size_t),
        ("peak_pagefile", ctypes.c_size_t),
    ]


_APIS: tuple | None = None


def _apis() -> tuple | None:
    """Load kernel32/psapi once, with 64-bit-safe handle types (a plain windll call truncates them)."""
    global _APIS
    if _APIS is None:
        if sys.platform != "win32":
            return None
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        psapi = ctypes.WinDLL("psapi", use_last_error=True)
        kernel.GetSystemTimes.argtypes = [ctypes.POINTER(wintypes.FILETIME)] * 3
        kernel.GetSystemTimes.restype = wintypes.BOOL
        kernel.GlobalMemoryStatusEx.argtypes = [ctypes.POINTER(_MemoryStatusEx)]
        kernel.GlobalMemoryStatusEx.restype = wintypes.BOOL
        kernel.GetTickCount64.restype = ctypes.c_ulonglong
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel.CloseHandle.restype = wintypes.BOOL
        kernel.QueryFullProcessImageNameW.argtypes = [
            wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)
        ]
        kernel.QueryFullProcessImageNameW.restype = wintypes.BOOL
        psapi.EnumProcesses.argtypes = [
            ctypes.POINTER(wintypes.DWORD), wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)
        ]
        psapi.EnumProcesses.restype = wintypes.BOOL
        psapi.GetProcessMemoryInfo.argtypes = [
            wintypes.HANDLE, ctypes.POINTER(_ProcessMemoryCounters), wintypes.DWORD
        ]
        psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
        _APIS = kernel, psapi
    return _APIS


def _cpu_times() -> tuple[int, int, int] | None:
    apis = _apis()
    if apis is None:
        return None
    idle, kernel, user = wintypes.FILETIME(), wintypes.FILETIME(), wintypes.FILETIME()
    if not apis[0].GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
        return None
    return tuple((ft.dwHighDateTime << 32) | ft.dwLowDateTime for ft in (idle, kernel, user))


def _memory() -> tuple[int, int, int, int]:
    apis = _apis()
    if apis is None:
        return 0, 0, 0, 0
    status = _MemoryStatusEx()
    status.length = ctypes.sizeof(_MemoryStatusEx)
    if not apis[0].GlobalMemoryStatusEx(ctypes.byref(status)):
        return 0, 0, 0, 0
    return (
        status.total_physical - status.available_physical,
        status.total_physical,
        status.total_pagefile - status.available_pagefile,
        status.total_pagefile,
    )


def _uptime_seconds() -> int:
    apis = _apis()
    return int(apis[0].GetTickCount64() / 1000) if apis else 0


def _disks() -> tuple[DiskUsage, ...]:
    disks = []
    for name in fixed_drives():
        try:
            usage = shutil.disk_usage(name + "\\")
        except OSError:
            continue
        disks.append(DiskUsage(name, usage.total, usage.free))
    return tuple(disks)


def _processes() -> tuple[int, tuple[ProcessUsage, ...]]:
    apis = _apis()
    if apis is None:
        return 0, ()
    kernel, psapi = apis
    size = 2048 * ctypes.sizeof(wintypes.DWORD)
    while True:
        ids = (wintypes.DWORD * (size // ctypes.sizeof(wintypes.DWORD)))()
        needed = wintypes.DWORD()
        if not psapi.EnumProcesses(ids, ctypes.sizeof(ids), ctypes.byref(needed)):
            return 0, ()
        if needed.value < ctypes.sizeof(ids):
            break
        size *= 2
    count = needed.value // ctypes.sizeof(wintypes.DWORD)
    totals: dict[str, list] = {}
    for pid in ids[:count]:
        if not pid:
            continue
        handle = kernel.OpenProcess(0x1010, False, pid)  # QUERY_LIMITED_INFORMATION | VM_READ
        if not handle:
            continue
        try:
            path = ctypes.create_unicode_buffer(1024)
            length = wintypes.DWORD(len(path))
            if not kernel.QueryFullProcessImageNameW(handle, 0, path, ctypes.byref(length)):
                continue
            counters = _ProcessMemoryCounters()
            counters.cb = ctypes.sizeof(_ProcessMemoryCounters)
            if not psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
                continue
        finally:
            kernel.CloseHandle(handle)
        name = path.value.rsplit("\\", 1)[-1] or f"PID {pid}"
        entry = totals.setdefault(name.casefold(), [name, 0])
        entry[1] += counters.working_set
    top = sorted(totals.values(), key=lambda entry: entry[1], reverse=True)[:TOP_PROCESSES]
    return count, tuple(ProcessUsage(name, memory) for name, memory in top)


def system_info() -> SystemInfo:
    name = ""
    if sys.platform == "win32":
        try:
            import winreg

            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0"
            ) as key:
                name = str(winreg.QueryValueEx(key, "ProcessorNameString")[0]).strip()
        except OSError:
            pass
    version = sys.getwindowsversion() if sys.platform == "win32" else None
    os_name = f"Windows {version.major}.{version.minor} (build {version.build})" if version else platform.platform()
    return SystemInfo(name or platform.processor() or "Unknown CPU", os.cpu_count() or 0, os_name, platform.node())


class Sampler:
    """Takes CPU/memory/disk/process readings; CPU load is a delta from the previous sample."""

    def __init__(self) -> None:
        self.info = system_info()
        self._prev = _cpu_times()

    def snapshot(self) -> Snapshot:
        now = _cpu_times()
        cpu = 0.0
        if now and self._prev:
            idle = now[0] - self._prev[0]
            total = (now[1] - self._prev[1]) + (now[2] - self._prev[2])
            if total > 0:
                cpu = max(0.0, min(100.0, 100.0 * (1.0 - idle / total)))
        if now:
            self._prev = now
        ram_used, ram_total, commit_used, commit_total = _memory()
        count, processes = _processes()
        return Snapshot(
            cpu_percent=cpu,
            ram_percent=100.0 * ram_used / ram_total if ram_total else 0.0,
            ram_used=ram_used,
            ram_total=ram_total,
            commit_percent=100.0 * commit_used / commit_total if commit_total else 0.0,
            commit_used=commit_used,
            commit_total=commit_total,
            disks=_disks(),
            processes=processes,
            process_count=count,
            uptime_seconds=_uptime_seconds(),
        )
