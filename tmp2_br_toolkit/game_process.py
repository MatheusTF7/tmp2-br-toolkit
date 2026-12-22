"""Tell whether the game may be running, without depending on its process name.

Two independent checks: processes whose executable lives in the game folders, and files that
another program holds open. Both use the Windows API through ctypes and report nothing on
other systems, where the toolkit does not run the game.
"""

import ctypes
import os
import sys
from pathlib import Path

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
GENERIC_READ = 0x80000000
OPEN_EXISTING = 3
ERROR_SHARING_VIOLATION = 32
ERROR_LOCK_VIOLATION = 33


def game_directories(root: Path, levels: int = 3) -> list[Path]:
    """The game folder, searched recursively, plus the executables of the nearest folder above it
    that has any (a bundle launcher). Only those launcher files count, not their whole folder."""
    root = root.resolve()
    locations = [root]
    for parent in list(root.parents)[:levels]:
        if parent.parent == parent:
            break
        launchers = sorted(child for child in parent.iterdir() if child.suffix.casefold() == ".exe" and child.is_file())
        if launchers:
            locations.extend(launchers)
            break
    return locations


def _process_images() -> list[Path]:
    if sys.platform != "win32":
        return []
    from ctypes import wintypes

    psapi = ctypes.WinDLL("psapi", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    size = 1024
    while True:
        ids = (wintypes.DWORD * size)()
        returned = wintypes.DWORD()
        if not psapi.EnumProcesses(ids, ctypes.sizeof(ids), ctypes.byref(returned)):
            return []
        count = returned.value // ctypes.sizeof(wintypes.DWORD)
        if count < size:
            break
        size *= 2

    images = []
    for process_id in ids[:count]:
        if process_id in (0, os.getpid()):
            continue
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, process_id)
        if not handle:
            continue
        try:
            buffer = ctypes.create_unicode_buffer(32768)
            length = wintypes.DWORD(len(buffer))
            if kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(length)):
                images.append(Path(buffer.value))
        finally:
            kernel32.CloseHandle(handle)
    return images


def running_game_processes(locations: list[Path]) -> list[str]:
    """Running executables inside a listed folder or equal to a listed executable."""
    folders = [os.path.normcase(str(item)) for item in locations if item.is_dir()]
    files = {os.path.normcase(str(item)) for item in locations if not item.is_dir()}
    running = []
    for image in _process_images():
        path = os.path.normcase(str(image))
        if path in files or any(path.startswith(folder + os.sep) for folder in folders):
            running.append(str(image))
    return sorted(set(running))


def _is_locked(path: Path) -> bool:
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateFileW.restype = wintypes.HANDLE
    handle = kernel32.CreateFileW(str(path), GENERIC_READ, 0, None, OPEN_EXISTING, 0, None)
    if handle == wintypes.HANDLE(-1).value:
        return ctypes.get_last_error() in (ERROR_SHARING_VIOLATION, ERROR_LOCK_VIOLATION)
    kernel32.CloseHandle(handle)
    return False


def locked_files(root: Path, paths: list[str]) -> list[str]:
    """Installation paths that another program holds open, so they cannot be replaced now."""
    if sys.platform != "win32":
        return []
    return [path for path in paths if (root / path).exists() and _is_locked(root / path)]
