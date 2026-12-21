"""Machine Optimizer: routine maintenance that is safe to run any time.

Stdlib only. Every task is one of two kinds:
- clean: delete junk from a short, fixed list of cache folders (Temp, Prefetch, crash reports,
  browser caches...). Only files are removed, links are never followed, locked files are skipped,
  and recent temp files are kept. Roots are checked before use (see _valid_root).
- command: run a built-in Windows maintenance tool by its full System32 path (DNS flush, DISM,
  SFC, chkdsk online scan, drive optimize). Nothing here deletes personal files or changes
  settings, and nothing needs the internet (DISM runs with /LimitAccess).

Tasks marked admin need administrator rights. When the app isn't elevated they run in a second
copy of this app started with `--optimizer-worker <id>` after ONE Windows permission prompt; it
reads a job file of task ids (validated against TASKS below, never free text) and reports back
through a log file.
"""

from __future__ import annotations

import ctypes
import fnmatch
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from . import cleaner_files as files
from . import cleaner_safety as safety

Cancel = Callable[[], bool]
_DAY = 86400
_COMMAND_TIMEOUT = 30 * 60
_LONG_TIMEOUT = 3 * 3600
_OK_DISM = {0, 3010}


@dataclass(frozen=True)
class Task:
    id: str
    title: str
    description: str
    admin: bool = False
    slow: bool = False
    clean: bool = False  # deletes cache files (can be estimated without running)


TASKS: tuple[Task, ...] = (
    Task("user_temp", "Temporary files (%TEMP%)",
         "Deletes files in your Temp folder that haven't changed for a day. Files in use are skipped.",
         clean=True),
    Task("browser_cache", "Browser caches",
         "Clears the cache (not passwords, cookies, history, or bookmarks) of Edge, Chrome, and Firefox.",
         clean=True),
    Task("thumbnails", "Thumbnail & icon cache",
         "Removes Explorer's thumbnail and icon cache files; Windows rebuilds them as needed.", clean=True),
    Task("crash_reports", "Crash dumps & error reports",
         "Deletes your old crash dumps and Windows Error Reporting files.", clean=True),
    Task("windows_temp", "Windows temp files",
         "Deletes files in C:\\Windows\\Temp that haven't changed for a day.", admin=True, clean=True),
    Task("prefetch", "Prefetch cache",
         "Deletes C:\\Windows\\Prefetch entries. Windows rebuilds them; the first launch of each app is a touch slower.",
         admin=True, clean=True),
    Task("system_reports", "System error reports",
         "Deletes old system-wide Windows Error Reporting files.", admin=True, clean=True),
    Task("dns", "Flush DNS cache", "Clears Windows' cached website addresses (ipconfig /flushdns).", admin=True),
    Task("dism_restore", "Repair Windows image (DISM)",
         "DISM /RestoreHealth, local sources only: scans for and repairs a damaged Windows component store.",
         admin=True, slow=True),
    Task("sfc", "Repair system files (SFC)",
         "sfc /scannow: checks protected Windows files and restores damaged ones.", admin=True, slow=True),
    Task("component_cleanup", "Clean up old Windows components",
         "DISM /StartComponentCleanup: removes superseded update files from the component store.",
         admin=True, slow=True),
    Task("disk_scan", "Check disk health",
         "chkdsk /scan on the system drive: an online, read-only scan that reports file system problems.",
         admin=True, slow=True),
    Task("optimize_drives", "Optimize drives",
         "Runs Windows' own optimizer on each fixed drive: TRIM on SSDs, defragmentation on hard disks.",
         admin=True, slow=True),
)
TASK_IDS = tuple(task.id for task in TASKS)
_BY_ID = {task.id: task for task in TASKS}


@dataclass
class TaskResult:
    id: str
    ok: bool
    message: str
    freed: int = 0
    skipped: bool = False


@dataclass
class Summary:
    results: list[TaskResult]
    free_before: int
    free_after: int

    @property
    def freed(self) -> int:
        return sum(r.freed for r in self.results)

    @property
    def done(self) -> int:
        return sum(1 for r in self.results if r.ok)


class OptimizerError(Exception):
    """Something went wrong; the message is safe to show the user."""


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except (AttributeError, OSError):
        return False


def system_drive() -> str:
    return os.environ.get("SystemDrive", "C:") + "\\"


def free_space() -> int:
    try:
        return shutil.disk_usage(system_drive()).free
    except OSError:
        return 0


# ------------------------------------------------------------------ folders to clean


@dataclass(frozen=True)
class CleanSpec:
    path: Path
    min_age_days: float | None = None  # only files not modified for this long; None = any age
    patterns: tuple[str, ...] = ()  # only files with these names (and no subfolders are entered)


def _env_path(name: str) -> Path | None:
    value = os.environ.get(name)
    return Path(value) if value else None


def _norm(path: object) -> str:
    return os.path.normcase(os.path.abspath(str(path)))


def _under(child: str, parent: str) -> bool:
    return child == parent or child.startswith(parent.rstrip("\\/") + os.sep)


def _valid_root(path: Path) -> bool:
    """A cache root is used only if it is a real folder, not a link, not shallow, and inside the
    user profile, the Windows folder, or ProgramData."""
    try:
        if not path.is_absolute() or not path.is_dir() or path.is_symlink():
            return False
        if os.path.normcase(os.path.realpath(path)) != _norm(path):
            return False  # a junction or link somewhere on the way
    except OSError:
        return False
    if len(path.parts) < 3:
        return False
    me = _norm(path)
    temp = _norm(_env_path("TEMP") or tempfile.gettempdir())
    for protected in safety.protected_exact():  # never a personal root, or a folder holding one
        if protected != temp and (me == protected or _under(protected, me)):
            return False
    bases = [_env_path(v) for v in ("USERPROFILE", "SystemRoot", "ProgramData")]
    return any(base is not None and me != _norm(base) and _under(me, _norm(base)) for base in bases)


def _is_own(path: str) -> bool:
    """This app's own unpacked files (PyInstaller _MEI folder) must never be cleaned."""
    own = getattr(sys, "_MEIPASS", None)
    return os.path.basename(path).startswith("_MEI") or bool(own and _under(_norm(path), _norm(own)))


def _browser_cache_folders() -> list[Path]:
    local = _env_path("LOCALAPPDATA")
    if local is None:
        return []
    out: list[Path] = []
    for data in (local / "Microsoft" / "Edge" / "User Data", local / "Google" / "Chrome" / "User Data"):
        try:
            profiles = [p for p in data.iterdir() if p.is_dir() and (p.name == "Default" or p.name.startswith("Profile "))]
        except OSError:
            continue
        for profile in profiles:
            for name in ("Cache", "Code Cache", "GPUCache"):
                out.append(profile / name)
    firefox = local / "Mozilla" / "Firefox" / "Profiles"
    try:
        out += [p / "cache2" for p in firefox.iterdir() if p.is_dir()]
    except OSError:
        pass
    return out


def clean_specs(task_id: str) -> list[CleanSpec]:
    local, root, data = _env_path("LOCALAPPDATA"), _env_path("SystemRoot"), _env_path("ProgramData")
    specs: list[CleanSpec] = []
    if task_id == "user_temp":
        specs.append(CleanSpec(_env_path("TEMP") or Path(tempfile.gettempdir()), 1))
    elif task_id == "browser_cache":
        specs += [CleanSpec(p) for p in _browser_cache_folders()]
    elif task_id == "thumbnails" and local:
        specs.append(CleanSpec(local / "Microsoft" / "Windows" / "Explorer", None, ("thumbcache_*.db", "iconcache_*.db")))
    elif task_id == "crash_reports" and local:
        specs += [CleanSpec(local / "CrashDumps", 1)]
        specs += [CleanSpec(local / "Microsoft" / "Windows" / "WER" / n, 1) for n in ("ReportArchive", "ReportQueue", "Temp")]
    elif task_id == "windows_temp" and root:
        specs.append(CleanSpec(root / "Temp", 1))
    elif task_id == "prefetch" and root:
        specs.append(CleanSpec(root / "Prefetch", None, ("*.pf",)))
    elif task_id == "system_reports" and data:
        specs += [CleanSpec(data / "Microsoft" / "Windows" / "WER" / n, 1) for n in ("ReportArchive", "ReportQueue", "Temp")]
    return specs


def clean_folder(
    root: Path,
    min_age_days: float | None = None,
    patterns: tuple[str, ...] = (),
    cancel: Cancel | None = None,
    dry_run: bool = False,
) -> tuple[int, int]:
    """Delete (or just measure) junk files under root. Returns (bytes, file count).

    Never removes root itself, never follows or removes links, skips anything locked, and only
    removes folders that were already old and are now empty.
    """
    if not _valid_root(root):
        return 0, 0
    cutoff = time.time() - min_age_days * _DAY if min_age_days else None
    freed = count = 0
    folders: list[tuple[str, float]] = []
    stack = [str(root)]
    while stack:
        if cancel is not None and cancel():
            break
        try:
            iterator = os.scandir(stack.pop())
        except OSError:
            continue
        with iterator:
            for entry in iterator:
                try:
                    if files.is_link(entry) or _is_own(entry.path):
                        continue
                    info = entry.stat(follow_symlinks=False)
                    if entry.is_dir(follow_symlinks=False):
                        if not patterns:
                            stack.append(entry.path)
                            folders.append((entry.path, info.st_mtime))
                        continue
                    if patterns and not any(fnmatch.fnmatch(entry.name.casefold(), p) for p in patterns):
                        continue
                    if cutoff is not None and info.st_mtime > cutoff:
                        continue
                    if not dry_run:
                        files._unlink(entry.path)
                    freed += info.st_size
                    count += 1
                except OSError:
                    continue  # locked or already gone: leave it
    if not dry_run and not patterns:
        for path, mtime in sorted(folders, key=lambda item: len(item[0]), reverse=True):
            if cutoff is None or mtime < cutoff:
                try:
                    os.rmdir(path)  # only succeeds when empty
                except OSError:
                    pass
    return freed, count


def estimate(task_id: str, cancel: Cancel | None = None) -> int | None:
    """Bytes a clean task could free right now, without deleting anything (None = not a clean task)."""
    task = _BY_ID.get(task_id)
    if task is None or not task.clean:
        return None
    total = 0
    for spec in clean_specs(task_id):
        total += clean_folder(spec.path, spec.min_age_days, spec.patterns, cancel, dry_run=True)[0]
    return total


# ------------------------------------------------------------------ commands


def _system32(name: str) -> str:
    return str(Path(os.environ.get("SystemRoot", "C:\\Windows")) / "System32" / name)


def _decode(data: bytes) -> str:
    if b"\x00" in data:  # sfc writes UTF-16
        data = data.replace(b"\x00", b"")
    return data.decode("utf-8", errors="replace")


def run_command(args: list[str], cancel: Cancel | None = None, timeout: float = _COMMAND_TIMEOUT) -> tuple[int, str]:
    """Run a tool, wait for it (stoppable), return (exit code, output text)."""
    try:
        proc = subprocess.Popen(
            args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except OSError as exc:
        raise OptimizerError(f"Couldn't start {Path(args[0]).name}: {exc.strerror or exc}") from exc
    deadline = time.monotonic() + timeout
    while True:
        try:
            out, _ = proc.communicate(timeout=0.5)
            return proc.returncode, _decode(out or b"")
        except subprocess.TimeoutExpired:
            if (cancel is not None and cancel()) or time.monotonic() > deadline:
                proc.terminate()
                try:
                    proc.communicate(timeout=5)
                except (subprocess.TimeoutExpired, OSError):
                    proc.kill()
                raise OptimizerError("Stopped." if cancel is not None and cancel() else "Took too long and was stopped.")


def _last_line(text: str) -> str:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return lines[-1][:200] if lines else ""


def fixed_drives() -> list[str]:
    if sys.platform != "win32":
        return []
    mask = ctypes.windll.kernel32.GetLogicalDrives()
    out = []
    for index in range(26):
        letter = chr(ord("A") + index)
        if mask & (1 << index) and ctypes.windll.kernel32.GetDriveTypeW(f"{letter}:\\") == 3:  # DRIVE_FIXED
            out.append(f"{letter}:")
    return out


def _sfc_result(code: int, text: str) -> TaskResult:
    low = " ".join(text.lower().split())
    if "did not find any integrity violations" in low:
        return TaskResult("sfc", True, "No system file problems found.")
    if "successfully repaired" in low:
        return TaskResult("sfc", True, "Found damaged system files and repaired them.")
    if "unable to fix" in low:
        return TaskResult("sfc", False, "Found damaged files it couldn't fix. Run DISM repair, restart, and try again.")
    if "pending" in low or "could not perform" in low:
        return TaskResult("sfc", False, "Windows needs a restart before it can check system files.")
    return TaskResult("sfc", code == 0, _last_line(text) or f"Finished with code {code}.")


def _run_command_task(task_id: str, cancel: Cancel | None) -> TaskResult:
    if task_id == "dns":
        code, text = run_command([_system32("ipconfig.exe"), "/flushdns"], cancel)
        return TaskResult(task_id, code == 0, "DNS cache flushed." if code == 0 else _last_line(text))
    if task_id == "dism_restore":
        code, text = run_command(
            [_system32("dism.exe"), "/Online", "/Cleanup-Image", "/RestoreHealth", "/LimitAccess"], cancel, _LONG_TIMEOUT
        )
        if code in _OK_DISM:
            return TaskResult(task_id, True, "Windows image is healthy." + (" Restart to finish." if code == 3010 else ""))
        return TaskResult(task_id, False, _last_line(text) or f"DISM stopped with code {code}.")
    if task_id == "sfc":
        code, text = run_command([_system32("sfc.exe"), "/scannow"], cancel, _LONG_TIMEOUT)
        return _sfc_result(code, text)
    if task_id == "component_cleanup":
        code, text = run_command(
            [_system32("dism.exe"), "/Online", "/Cleanup-Image", "/StartComponentCleanup"], cancel, _LONG_TIMEOUT
        )
        ok = code in _OK_DISM
        return TaskResult(task_id, ok, "Old Windows components cleaned up." if ok else _last_line(text))
    if task_id == "disk_scan":
        drive = system_drive().rstrip("\\")
        code, text = run_command([_system32("chkdsk.exe"), drive, "/scan"], cancel, _LONG_TIMEOUT)
        if code == 0:
            return TaskResult(task_id, True, f"No file system problems found on {drive}.")
        if code in (1, 2):
            return TaskResult(task_id, True, f"{drive} was checked and Windows handled what it found.")
        return TaskResult(task_id, False, f"Problems were found on {drive}. Run chkdsk /f at the next restart.")
    if task_id == "optimize_drives":
        drives = fixed_drives()
        if not drives:
            return TaskResult(task_id, False, "No fixed drives found.")
        good: list[str] = []
        bad: list[str] = []
        for drive in drives:
            code, _text = run_command([_system32("defrag.exe"), drive, "/O"], cancel, _LONG_TIMEOUT)
            (good if code == 0 else bad).append(drive)
        message = f"Optimized {', '.join(good)}." if good else "Couldn't optimize any drive."
        if bad:
            message += f" Skipped {', '.join(bad)} (not supported)."
        return TaskResult(task_id, bool(good), message)
    raise OptimizerError(f"Unknown task: {task_id}")


def _run_clean_task(task_id: str, cancel: Cancel | None) -> TaskResult:
    freed = count = 0
    for spec in clean_specs(task_id):
        spec_freed, spec_count = clean_folder(spec.path, spec.min_age_days, spec.patterns, cancel)
        freed, count = freed + spec_freed, count + spec_count
    if cancel is not None and cancel():
        return TaskResult(task_id, False, "Stopped.", freed, skipped=True)
    return TaskResult(task_id, True, f"Removed {count:,} files." if count else "Nothing to remove.", freed)


def run_task(task_id: str, cancel: Cancel | None = None) -> TaskResult:
    """Run one task in this process (admin tasks need this process to be elevated)."""
    task = _BY_ID.get(task_id)
    if task is None:
        raise OptimizerError(f"Unknown task: {task_id}")
    if task.admin and not is_admin():
        return TaskResult(task_id, False, "Needs administrator permission.", skipped=True)
    try:
        return _run_clean_task(task_id, cancel) if task.clean else _run_command_task(task_id, cancel)
    except OptimizerError as exc:
        return TaskResult(task_id, False, str(exc), skipped=str(exc) == "Stopped.")
    except Exception as exc:  # one broken task must not stop the rest
        return TaskResult(task_id, False, f"Unexpected error: {exc}")


# ------------------------------------------------------------------ elevated helper


def run_dir() -> Path:
    base = _env_path("LOCALAPPDATA") or Path(tempfile.gettempdir())
    return base / "ProjectHub" / "optimizer"


_RUN_ID = re.compile(r"[0-9a-f]{32}")


def _job_files(run_id: str) -> tuple[Path, Path, Path]:
    if not _RUN_ID.fullmatch(run_id):
        raise OptimizerError("Bad run id.")
    folder = run_dir()
    return folder / f"run-{run_id}.json", folder / f"run-{run_id}.log", folder / f"run-{run_id}.stop"


def run_worker(run_id: str) -> int:
    """Entry point of the elevated copy: do the admin tasks listed in the job file, log progress."""
    try:
        job_path, log_path, stop_path = _job_files(run_id)
        data = json.loads(job_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, OptimizerError):
        return 2
    ids = [i for i in data.get("tasks", []) if isinstance(i, str) and i in _BY_ID and _BY_ID[i].admin]

    def log(entry: dict) -> None:
        with open(log_path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry) + "\n")

    cancel = stop_path.exists
    for task_id in ids:
        if cancel():
            log({"id": task_id, "state": "done", "ok": False, "message": "Stopped.", "freed": 0, "skipped": True})
            continue
        log({"id": task_id, "state": "start"})
        result = run_task(task_id, cancel)
        log({"id": task_id, "state": "done", "ok": result.ok, "message": result.message,
             "freed": result.freed, "skipped": result.skipped})
    log({"state": "finished"})
    return 0


def _launch_elevated(run_id: str, cancel: Cancel | None, on_tick: Callable[[], None]) -> None:
    from .cleaner_apps import CleanerError, _shell_execute_wait

    frozen = bool(getattr(sys, "frozen", False))
    args = f"--optimizer-worker {run_id}" if frozen else f"-m project_hub --optimizer-worker {run_id}"
    cwd = None if frozen else str(Path(__file__).resolve().parents[2])
    try:
        _shell_execute_wait(sys.executable, args, None, show=0, on_tick=on_tick, cwd=cwd)
    except CleanerError as exc:
        raise OptimizerError("Windows administrator permission was not given.") from exc


def _read_new(log_path: Path, offset: int) -> tuple[list[dict], int]:
    try:
        with open(log_path, "rb") as handle:
            handle.seek(offset)
            raw = handle.read()
    except OSError:
        return [], offset
    complete = raw.rfind(b"\n") + 1
    entries: list[dict] = []
    for line in raw[:complete].decode("utf-8", errors="replace").splitlines():
        try:
            entries.append(json.loads(line.lstrip("\ufeff")))
        except ValueError:
            continue
    return entries, offset + complete


def _run_elevated(
    ids: list[str],
    emit: Callable[[str, str, object], None],
    cancel: Cancel | None,
    launcher: Callable[[str, Cancel | None, Callable[[], None]], None] = _launch_elevated,
) -> list[TaskResult]:
    run_id = uuid.uuid4().hex
    job_path, log_path, stop_path = _job_files(run_id)
    job_path.parent.mkdir(parents=True, exist_ok=True)
    job_path.write_text(json.dumps({"tasks": ids}), encoding="utf-8")
    log_path.write_text("", encoding="utf-8")
    results: dict[str, TaskResult] = {}
    state = {"offset": 0}

    def tick() -> None:
        if cancel is not None and cancel() and not stop_path.exists():
            stop_path.write_text("stop", encoding="utf-8")
        entries, state["offset"] = _read_new(log_path, state["offset"])
        for entry in entries:
            task_id = entry.get("id")
            if task_id not in _BY_ID:
                continue
            if entry.get("state") == "start":
                emit("start", task_id, None)
            elif entry.get("state") == "done":
                result = TaskResult(
                    task_id, bool(entry.get("ok")), str(entry.get("message", ""))[:300],
                    int(entry.get("freed") or 0), bool(entry.get("skipped")),
                )
                results[task_id] = result
                emit("done", task_id, result)

    reason = "The administrator helper didn't run this."
    try:
        launcher(run_id, cancel, tick)
        tick()
    except OptimizerError as exc:
        reason = str(exc)
    finally:
        for path in (job_path, log_path, stop_path):
            try:
                path.unlink()
            except OSError:
                pass
    for task_id in ids:
        if task_id not in results:
            results[task_id] = TaskResult(task_id, False, reason, skipped=True)
            emit("done", task_id, results[task_id])
    return [results[i] for i in ids]


def optimize(
    ids: list[str],
    emit: Callable[[str, str, object], None],
    cancel: Cancel | None = None,
    launcher: Callable[[str, Cancel | None, Callable[[], None]], None] = _launch_elevated,
) -> Summary:
    """Run the chosen tasks in order. emit(event, task_id, payload) reports "start" and "done"."""
    ordered = [task.id for task in TASKS if task.id in set(ids)]
    before = free_space()
    results: dict[str, TaskResult] = {}
    admin_ids = [i for i in ordered if _BY_ID[i].admin]
    for task_id in ordered:
        if task_id in admin_ids:
            continue
        if cancel is not None and cancel():
            results[task_id] = TaskResult(task_id, False, "Stopped.", skipped=True)
            emit("done", task_id, results[task_id])
            continue
        emit("start", task_id, None)
        results[task_id] = run_task(task_id, cancel)
        emit("done", task_id, results[task_id])
    if admin_ids:
        if is_admin():
            for task_id in admin_ids:
                if cancel is not None and cancel():
                    results[task_id] = TaskResult(task_id, False, "Stopped.", skipped=True)
                else:
                    emit("start", task_id, None)
                    results[task_id] = run_task(task_id, cancel)
                emit("done", task_id, results[task_id])
        else:
            for result in _run_elevated(admin_ids, emit, cancel, launcher):
                results[result.id] = result
    return Summary([results[i] for i in ordered], before, free_space())
