"""Layout-true conversions through the Microsoft Word already installed on this PC.

Word is driven by a fixed PowerShell script. File paths travel in environment variables, never
inside the script, so a file name can't inject commands. The source opens read-only with macros
disabled. Nothing is downloaded or installed.
"""

from __future__ import annotations

import os
import subprocess
import sys
from functools import lru_cache
from pathlib import Path

_PROG_ID = "Word.Application"
_TIMEOUT = 180
_NO_WINDOW = 0x08000000

# 17 = PDF, 16 = .docx. "?" is a throwaway password, so a protected file errors instead of prompting.
_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$src = $env:LOCALKIT_SRC
$dst = $env:LOCALKIT_DST
$before = @(Get-Process WINWORD -ErrorAction SilentlyContinue | ForEach-Object Id)
$app = New-Object -ComObject Word.Application
Get-Process WINWORD -ErrorAction SilentlyContinue | Where-Object { $before -notcontains $_.Id } |
    ForEach-Object {
        $line = (Get-CimInstance Win32_Process -Filter "ProcessId=$($_.Id)").CommandLine
        if ($line -match '/automation') { [Console]::Out.WriteLine("PID $($_.Id)"); [Console]::Out.Flush() }
    }
try {
    $app.Visible = $false
    $app.DisplayAlerts = 0
    $app.AutomationSecurity = 3
    $doc = $app.Documents.Open($src, $false, $true, $false, "?")
    try {
        if ($dst.EndsWith('.pdf')) { $doc.ExportAsFixedFormat($dst, 17) }
        else { $doc.SaveAs2([string]$dst, 16) }
    } finally { try { $doc.Close($false) } catch {} }
} finally { try { $app.Quit() } catch {} }
"""


class OfficeError(Exception):
    """Office could not convert the file."""


@lru_cache(maxsize=None)
def available() -> bool:
    """Is Microsoft Word installed? Read-only registry lookup."""
    if sys.platform != "win32" or os.environ.get("LOCALKIT_NO_OFFICE"):
        return False
    import winreg

    try:
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, _PROG_ID + r"\CurVer"))
    except OSError:
        return False
    return True


def _system(*parts: str) -> str:
    return str(Path(os.environ.get("SystemRoot", r"C:\Windows"), "System32", *parts))


def _kill_hidden(output: str) -> None:
    """After a hang, end only the automation instance this run started (never the user's Word)."""
    for line in output.splitlines():
        if line.startswith("PID ") and line[4:].strip().isdigit():
            subprocess.run(
                [_system("taskkill.exe"), "/F", "/PID", line[4:].strip(), "/FI", "IMAGENAME eq WINWORD.EXE"],
                capture_output=True, creationflags=_NO_WINDOW,
            )


def convert(source: Path, target: Path) -> None:
    env = dict(os.environ, LOCALKIT_SRC=str(source.resolve()), LOCALKIT_DST=str(target.resolve()))
    running = subprocess.Popen(
        [_system("WindowsPowerShell", "v1.0", "powershell.exe"), "-NoProfile", "-NonInteractive", "-Command", _SCRIPT],
        env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
        text=True, errors="replace", creationflags=_NO_WINDOW,
    )
    try:
        output, errors = running.communicate(timeout=_TIMEOUT)
    except subprocess.TimeoutExpired:
        running.kill()
        output, _ = running.communicate()
        _kill_hidden(output)
        raise OfficeError(
            "Microsoft Word did not finish. Open Word and check for an activation or other "
            "message, then try again."
        ) from None
    if running.returncode != 0:
        reason = next((line.strip() for line in errors.splitlines() if line.strip()), "no reason given")
        raise OfficeError(f"Microsoft Word couldn't convert {source.name}: {reason}")
