"""Cleaner: installed apps, their size and install date, uninstalling, and leftover cleanup.

Stdlib only (winreg, ctypes, subprocess). Apps come from Windows' own Uninstall registry
lists; uninstalling runs the app's own uninstaller (Windows asks for permission itself when it
needs it). Only after an uninstall really succeeded are the app's leftover folders deleted,
and only folders whose name matches the app exactly in the usual per-user and shared data
places. Windows components, runtimes, drivers, and security tools are never listed.
"""

from __future__ import annotations

import ctypes
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable
from ctypes import wintypes
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from . import cleaner_files as files
from . import cleaner_safety as safety

_UNINSTALL_PATHS = (
    ("HKLM", r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
    ("HKLM", r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
    ("HKCU", r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
)
_OK_EXIT_CODES = {0, 3010, 1641}  # success, success + reboot needed, reboot started
_NOT_RUN = {"cmd.exe", "powershell.exe", "pwsh.exe", "wscript.exe", "cscript.exe", "mshta.exe", "regsvr32.exe"}
_SIZE_BUDGET = 1.0  # seconds per app when Windows has no size and we measure the folder
_TOTAL_SIZE_BUDGET = 25.0

# Never listed: runtimes, drivers, Windows pieces, security, databases that hold user data.
_PROTECTED_NAME = re.compile(
    r"redistributable|visual c\+\+|vcredist|\.net (?:runtime|core|desktop|sdk|framework|host)|"
    r"asp\.net|windows (?:sdk|software development|driver|desktop runtime|app certification|kits?|"
    r"subsystem|security|defender|update)|webview2|microsoft edge|microsoft update|directx|"
    r"vulkan|openal|physx|driver|chipset|firmware|bios\b|management engine|serial io|"
    r"realtek|bluetooth|intel\(r\)|intel .*(?:graphics|wireless|rapid|ethernet|management|dptf)|"
    r"nvidia (?:graphics|display|hd audio|physx|control panel)|amd (?:software|chipset|radeon)|"
    r"defender|antivirus|endpoint|security (?:essentials|intelligence)|bitlocker|tpm|hyper-v|"
    r"virtual(?:ization| machine platform)|vmware tools|guest additions|sql server|"
    r"microsoft (?:store|gaming services|xbox identity)|gaming services|app installer",
    re.IGNORECASE,
)
_GENERIC_FOLDER_NAMES = {
    "microsoft", "windows", "common files", "packages", "programs", "temp", "google", "apple",
    "adobe", "intel", "nvidia", "amd", "java", "oracle", "mozilla", "python", "nodejs", "git",
    "jetbrains", "docker", "windowsapps", "internet explorer", "dotnet", "reference assemblies",
    "uninstall information", "installer", "microsoft shared", "modifiableqwindowsapps",
    "microsoft office", "microsoft visual studio", "microsoft sql server", "microsoft sdks",
    "windows kits", "msbuild", "windows nt", "windows mail", "windows media player", "windows defender",
    "windows photo viewer", "windows portable devices", "windows security", "common", "shared",
    "microsoft.net", "microsoft analysis services", "iis", "iis express", "visual studio",
}
_VERSION_TAIL = re.compile(
    r"\s*[\(\[].*?[\)\]]|\s+v?\d[\d.]*(?:\s*\(.*\))?$|\s+(?:x64|x86|64-bit|32-bit|amd64)$", re.IGNORECASE
)


class CleanerError(Exception):
    """Something went wrong; the message is safe to show the user."""


@dataclass(frozen=True)
class InstalledApp:
    key: str  # "HKLM\\...\\Uninstall\\<id>", identifies the app for the uninstaller check
    name: str
    publisher: str = ""
    version: str = ""
    size: int | None = None  # bytes
    size_is_estimate: bool = False
    installed: datetime | None = None
    install_location: str = ""
    uninstall: str = ""
    quiet_uninstall: str = ""


@dataclass
class UninstallResult:
    app: InstalledApp
    ok: bool
    message: str
    removed: list[Path] = field(default_factory=list)
    failed: list[tuple[Path, str]] = field(default_factory=list)
    freed: int = 0


# ------------------------------------------------------------------ listing


def _filetime(value: int) -> datetime | None:
    try:
        return datetime(1601, 1, 1) + timedelta(microseconds=value // 10)
    except (OverflowError, ValueError):
        return None


def parse_entry(key: str, values: dict, last_write: int = 0) -> InstalledApp | None:
    """One Uninstall registry entry -> an app, or None when it must not be listed."""
    name = str(values.get("DisplayName") or "").strip()
    if not name or not (values.get("UninstallString") or values.get("QuietUninstallString")):
        return None
    if values.get("SystemComponent") == 1 or values.get("ParentKeyName") or values.get("ParentDisplayName"):
        return None
    if str(values.get("ReleaseType") or "").casefold() in {"update", "hotfix", "security update", "service pack"}:
        return None
    if values.get("NoRemove") == 1 or re.match(r"^(?:kb\d{6,}|update for|security update|hotfix)", name, re.I):
        return None
    publisher = str(values.get("Publisher") or "").strip()
    if _PROTECTED_NAME.search(name) or (
        publisher.casefold().startswith("microsoft") and re.search(r"runtime|framework|component|\bsdk\b", name, re.I)
    ):
        return None
    kb = values.get("EstimatedSize")
    size = int(kb) * 1024 if isinstance(kb, int) and kb > 0 else None
    installed: datetime | None = None
    raw_date = str(values.get("InstallDate") or "")
    if re.fullmatch(r"\d{8}", raw_date):
        try:
            installed = datetime.strptime(raw_date, "%Y%m%d")
        except ValueError:
            installed = None
    if installed is None and last_write:
        installed = _filetime(last_write)
    return InstalledApp(
        key=key,
        name=name,
        publisher=publisher,
        version=str(values.get("DisplayVersion") or "").strip(),
        size=size,
        installed=installed,
        install_location=str(values.get("InstallLocation") or "").strip().strip('"'),
        uninstall=str(values.get("UninstallString") or "").strip(),
        quiet_uninstall=str(values.get("QuietUninstallString") or "").strip(),
    )


def _read_registry() -> list[tuple[str, dict, int]]:
    if sys.platform != "win32":
        raise CleanerError("Listing installed apps is only available on Windows.")
    import winreg

    hives = {"HKLM": winreg.HKEY_LOCAL_MACHINE, "HKCU": winreg.HKEY_CURRENT_USER}
    out: list[tuple[str, dict, int]] = []
    for hive_name, path in _UNINSTALL_PATHS:
        try:
            root = winreg.OpenKey(hives[hive_name], path)
        except OSError:
            continue
        with root:
            count = winreg.QueryInfoKey(root)[0]
            for index in range(count):
                try:
                    sub = winreg.EnumKey(root, index)
                    with winreg.OpenKey(root, sub) as entry:
                        last_write = winreg.QueryInfoKey(entry)[2]
                        values: dict = {}
                        for i in range(winreg.QueryInfoKey(entry)[1]):
                            value_name, data, _kind = winreg.EnumValue(entry, i)
                            values[value_name] = data
                except OSError:
                    continue
                out.append((f"{hive_name}\\{path}\\{sub}", values, last_write))
    return out


def list_apps(cancel: Callable[[], bool] | None = None) -> list[InstalledApp]:
    """Installed apps (without system pieces), biggest first. Missing sizes are measured."""
    apps: dict[str, InstalledApp] = {}
    for key, values, last_write in _read_registry():
        app = parse_entry(key, values, last_write)
        if app is not None:
            apps.setdefault(app.name.casefold() + "|" + app.version, app)
    listed = list(apps.values())
    deadline = time.monotonic() + _TOTAL_SIZE_BUDGET
    for index, app in enumerate(listed):
        if app.size is not None or time.monotonic() > deadline:
            continue
        if cancel is not None and cancel():
            break
        measured = _measure(app.install_location)
        if measured:
            listed[index] = InstalledApp(**{**app.__dict__, "size": measured, "size_is_estimate": True})
    listed.sort(key=lambda app: app.size or 0, reverse=True)
    return listed


def _measure(location: str) -> int | None:
    if not location or not os.path.isdir(location):
        return None
    start = time.monotonic()
    try:
        return files.tree_size(location, cancel=lambda: time.monotonic() - start > _SIZE_BUDGET)[0] or None
    except files.Cancelled:
        return None


def still_installed(app: InstalledApp) -> bool:
    if sys.platform != "win32":
        return False
    import winreg

    hive_name, _, subkey = app.key.partition("\\")
    hive = winreg.HKEY_LOCAL_MACHINE if hive_name == "HKLM" else winreg.HKEY_CURRENT_USER
    try:
        winreg.CloseKey(winreg.OpenKey(hive, subkey))
    except OSError:
        return False
    return True


# ------------------------------------------------------------------ leftovers


def _squash(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.casefold())


def _name_candidates(app: InstalledApp) -> list[str]:
    names = [app.name, _VERSION_TAIL.sub("", app.name).strip()]
    if app.install_location:
        names.append(Path(app.install_location).name)
    out: list[str] = []
    for name in names:
        if len(_squash(name)) >= 4 and _squash(name) not in {_squash(g) for g in _GENERIC_FOLDER_NAMES}:
            if name not in out:
                out.append(name)
    return out


def _data_roots() -> list[Path]:
    roots = []
    for var, sub in (("LOCALAPPDATA", ""), ("LOCALAPPDATA", "Programs"), ("APPDATA", ""), ("PROGRAMDATA", "")):
        base = os.environ.get(var)
        if base:
            roots.append(Path(base) / sub if sub else Path(base))
    return roots


def _program_roots() -> list[Path]:
    return [Path(v) for v in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")) if v]


def leftover_refusal(path: Path) -> str | None:
    """Gate for leftovers: app-data folders and the app's own install folder, nothing else."""
    norm = safety._norm(path)
    if not path.is_absolute() or os.path.dirname(norm) == norm:
        return "not a usable folder"
    if safety.is_sensitive_dir_name(path.name) or any(safety.is_sensitive_dir_name(p) for p in path.parts):
        return "holds keys or credentials"
    if _squash(path.name) in {_squash(g) for g in _GENERIC_FOLDER_NAMES}:
        return "shared folder"
    for root in _data_roots() + _program_roots():
        rn = safety._norm(root)
        if safety._under(norm, rn) and norm != rn:
            depth = len(Path(norm).parts) - len(Path(rn).parts)
            if depth <= 2:  # <root>\App or <root>\Publisher\App, never deeper guesses
                return None
    # a custom install folder (D:\Tools\App): only a real folder, at least two levels deep,
    # and nothing that contains protected places
    if len(Path(norm).parts) >= 3:
        return safety.refusal(path)
    return "too close to a drive root"


def _related(folder_name: str, app: InstalledApp) -> bool:
    """The install folder's name and the app's name (or publisher) overlap."""
    folder = _squash(folder_name)
    if len(folder) < 3:
        return False
    for other in (app.name, _VERSION_TAIL.sub("", app.name), app.publisher):
        other = _squash(other)
        if len(other) >= 3 and (folder in other or other in folder):
            return True
    return False


def find_leftovers(app: InstalledApp) -> list[Path]:
    """Folders this app leaves behind that are safe to remove with it (exact-name matches)."""
    found: list[Path] = []
    names = _name_candidates(app)
    publisher_names = [app.publisher] if len(_squash(app.publisher)) >= 3 else []
    for root in _data_roots() + _program_roots():
        for name in names:
            candidates = [root / name] + [root / pub / name for pub in publisher_names]
            for candidate in candidates:
                if candidate.is_dir() and not candidate.is_symlink() and leftover_refusal(candidate) is None:
                    if candidate not in found:
                        found.append(candidate)
    if app.install_location:
        location = Path(app.install_location)
        if (
            location.is_dir()
            and not location.is_symlink()
            and _related(location.name, app)  # never a shared parent like D:\Tools or D:\Games
            and leftover_refusal(location) is None
            and location not in found
        ):
            found.append(location)
    # drop folders inside another listed folder (deleting the parent covers them)
    return [p for p in found if not any(o != p and safety._under(safety._norm(p), safety._norm(o)) for o in found)]


# ------------------------------------------------------------------ uninstall


def split_command(command: str) -> tuple[str, str]:
    command = command.strip()
    if command.startswith('"'):
        end = command.find('"', 1)
        return (command[1:end], command[end + 1:].strip()) if end > 0 else (command.strip('"'), "")
    match = re.match(r"(.+?\.(?:exe|bat|cmd|com))(?:\s+(.*))?$", command, re.IGNORECASE)
    return (match.group(1), (match.group(2) or "").strip()) if match else (command, "")


def _command_for(app: InstalledApp) -> tuple[str, str]:
    command = app.quiet_uninstall or app.uninstall
    exe, args = split_command(command)
    if os.path.basename(exe).casefold() in {"msiexec.exe", "msiexec"}:
        guid = re.search(r"\{[0-9A-Fa-f-]{36}\}", args)
        if guid and not app.quiet_uninstall:
            return exe, f"/x {guid.group(0)} /qn /norestart"  # /I would only open the "modify" page
    return exe, args


def _shell_execute_wait(
    exe: str,
    args: str,
    cancel: Callable[[], bool] | None,
    *,
    show: int = 1,
    on_tick: Callable[[], None] | None = None,
    cwd: str | None = None,
) -> int:
    """Run elevated (Windows shows its own permission prompt) and wait for the exit code.

    on_tick runs about twice a second while waiting (progress polling).
    """

    class Info(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD), ("fMask", ctypes.c_ulong), ("hwnd", wintypes.HWND),
            ("lpVerb", wintypes.LPCWSTR), ("lpFile", wintypes.LPCWSTR),
            ("lpParameters", wintypes.LPCWSTR), ("lpDirectory", wintypes.LPCWSTR),
            ("nShow", ctypes.c_int), ("hInstApp", wintypes.HINSTANCE), ("lpIDList", ctypes.c_void_p),
            ("lpClass", wintypes.LPCWSTR), ("hkeyClass", wintypes.HKEY), ("dwHotKey", wintypes.DWORD),
            ("hIcon", wintypes.HANDLE), ("hProcess", wintypes.HANDLE),
        ]

    info = Info()
    info.cbSize = ctypes.sizeof(Info)
    info.fMask = 0x40  # SEE_MASK_NOCLOSEPROCESS
    info.lpVerb, info.lpFile, info.lpParameters, info.nShow = "runas", exe, args or None, show
    info.lpDirectory = cwd
    if not ctypes.windll.shell32.ShellExecuteExW(ctypes.byref(info)):
        raise CleanerError("Windows didn't allow the program to start (permission was declined).")
    kernel = ctypes.windll.kernel32
    try:
        while kernel.WaitForSingleObject(info.hProcess, 500) == 0x102:  # WAIT_TIMEOUT
            if on_tick is not None:
                on_tick()
            if cancel is not None and cancel():
                raise CleanerError("Stopped waiting for the uninstaller (it may still be running).")
        code = wintypes.DWORD()
        kernel.GetExitCodeProcess(info.hProcess, ctypes.byref(code))
        return int(code.value)
    finally:
        kernel.CloseHandle(info.hProcess)


def run_uninstaller(exe: str, args: str, cancel: Callable[[], bool] | None = None) -> int:
    commandline = f'"{exe}" {args}'.strip()
    try:
        proc = subprocess.Popen(commandline, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if args else 0)
    except OSError as exc:
        if getattr(exc, "winerror", None) == 740:  # needs administrator
            return _shell_execute_wait(exe, args, cancel)
        raise CleanerError(f"Couldn't start the uninstaller: {exc.strerror or exc}") from exc
    while True:
        try:
            return proc.wait(timeout=0.5)
        except subprocess.TimeoutExpired:
            if cancel is not None and cancel():
                raise CleanerError("Stopped waiting for the uninstaller (it may still be running).") from None


def uninstall_app(
    app: InstalledApp,
    cancel: Callable[[], bool] | None = None,
    progress: Callable[[str], None] | None = None,
    leftovers: list[Path] | None = None,
) -> UninstallResult:
    """Run the app's uninstaller; only if that worked, delete its leftover folders for good."""
    exe, args = _command_for(app)
    if not exe or os.path.basename(exe).casefold() in _NOT_RUN:
        return UninstallResult(app, False, "This app uses a custom uninstall command I won't run. Use Windows Settings.")
    if not os.path.isfile(exe) and os.path.basename(exe).casefold() not in {"msiexec.exe", "msiexec"}:
        return UninstallResult(app, False, "The uninstaller file is missing. Windows Settings can repair or remove this entry.")
    if progress:
        progress(f"Uninstalling {app.name}…")
    try:
        code = run_uninstaller(exe, args, cancel)
    except CleanerError as exc:
        return UninstallResult(app, False, str(exc))
    if code not in _OK_EXIT_CODES and still_installed(app):
        return UninstallResult(app, False, f"The uninstaller reported a problem (exit code {code}). Nothing else was deleted.")
    if progress:
        progress(f"Removing leftover files of {app.name}…")
    targets = leftovers if leftovers is not None else find_leftovers(app)
    allowed = [path for path in targets if path.exists() and leftover_refusal(path) is None]
    removed: list[Path] = []
    failed: list[tuple[Path, str]] = []
    freed = 0
    for path in allowed:
        errors: list[str] = []
        before = files.tree_size(path)[0]
        files._remove_tree(str(path), errors)
        if os.path.lexists(path):
            failed.append((path, errors[0] if errors else "still exists"))
        else:
            removed.append(path)
            freed += before
    note = f" (restart Windows to finish)" if code in {3010, 1641} else ""
    return UninstallResult(app, True, f"Uninstalled{note}.", removed, failed, freed)
