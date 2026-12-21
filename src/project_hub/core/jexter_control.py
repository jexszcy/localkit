"""BIT control: installed apps, browser shortcuts, and PowerShell typing.

Stdlib + Windows APIs through ctypes only. No network, no extra dependencies.
Destructive requests (delete, wipe, uninstall, shutdown, ...) and dangerous key
combos are refused here; the brain can never reach these kinds (see jexter_brain).
"""

from __future__ import annotations

import ctypes
import json
import os
import re
import subprocess
import time
from ctypes import wintypes
from pathlib import Path

from .jexter import (
    _HERE_WORDS,
    Command,
    CommandResult,
    JexterError,
    _user32,
    focus_window,
    last_folder,
    list_open_windows,
    resolve_folder,
)

KINDS = {
    "apps", "browser", "blocked", "shell", "shell_type", "learn", "machine", "teach",
}

_MAX_APPS_SHOWN = 60
_MAX_TYPED = 500
_FOCUS_DELAY = 0.3  # ponytail: fixed wait for focus to settle; poll the foreground window if flaky

# ---------------------------------------------------------------- safety

_BLOCKED_START = re.compile(
    r"^(?:please\s+)?(?:delete|remove|erase|purge|wipe|format|uninstall|destroy|kill|"
    r"terminate|shutdown|shut\s+down|restart|reboot|power\s+off|sign\s+out|log\s?off|"
    r"rm|rmdir|rd|del|empty|clear|drop|trash)\b",
    re.IGNORECASE,
)
_BLOCKED_ANYWHERE = re.compile(
    r"recycle\s+bin|clear\s+(?:browsing\s+)?data|rm\s+-rf|format\s+[a-z]:", re.IGNORECASE
)
_BLOCKED_KEYS = ({"alt", "f4"}, {"win", "r"}, {"win", "x"})  # Run box, power menu, bare Alt+F4
_BLOCKED_KEY_NAMES = {"delete", "del", "remove", "erase"}
BLOCKED_MESSAGE = (
    "I won't do destructive things (delete, wipe, uninstall, shut down, clear data…). "
    "Do that yourself."
)


def blocked_reason(text: str) -> str | None:
    raw = " ".join(text.split())
    if _BLOCKED_START.match(raw) or _BLOCKED_ANYWHERE.search(raw):
        return BLOCKED_MESSAGE
    return None


# ---------------------------------------------------------------- installed apps


def _start_menu_roots() -> list[Path]:
    roots = []
    for var in ("ProgramData", "APPDATA"):
        base = os.environ.get(var)
        if base:
            roots.append(Path(base) / "Microsoft" / "Windows" / "Start Menu" / "Programs")
    return roots


_apps_cache: dict[str, str] | None = None


def _store_apps() -> dict[str, str]:
    """Start-menu apps incl. Microsoft Store ones (Sticky Notes...) via Windows' Get-StartApps."""
    try:
        proc = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
             "Get-StartApps | ConvertTo-Json -Compress"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        data = json.loads(proc.stdout or "[]")
    except (OSError, subprocess.SubprocessError, ValueError):
        return {}
    if isinstance(data, dict):
        data = [data]
    return {
        str(item["Name"]).strip(): "shell:AppsFolder\\" + str(item["AppID"])
        for item in data
        if isinstance(item, dict) and item.get("Name") and item.get("AppID")
    }


def installed_apps(roots: list[Path] | None = None, *, refresh: bool = False) -> dict[str, str]:
    """Name -> launch target for installed desktop and Store apps.

    Default call is cached for the session (ponytail: restart BIT after installing an app,
    or pass refresh=True). Passing roots scans only those Start Menu folders (tests).
    """
    global _apps_cache
    if roots is None and _apps_cache is not None and not refresh:
        return _apps_cache
    apps: dict[str, str] = {} if roots is not None else _store_apps()
    for root in roots if roots is not None else _start_menu_roots():
        try:
            links = sorted(root.rglob("*.lnk"))
        except OSError:
            continue
        for link in links:
            name = link.stem.strip()
            if name and "uninstall" not in name.casefold():
                apps.setdefault(name, str(link))
    apps = {n: t for n, t in apps.items() if "uninstall" not in n.casefold()}
    if roots is None:
        _apps_cache = apps
    return apps


def find_app(name: str, apps: dict[str, str] | None = None) -> tuple[str, str] | None:
    """(name, launch target): exact name first, then a unique partial match."""
    apps = installed_apps() if apps is None else apps
    needle = name.strip().casefold()
    if not needle:
        return None
    for app, target in apps.items():
        if app.casefold() == needle:
            return app, target
    squashed = re.sub(r"[^a-z0-9]", "", needle)  # "GitHub.Desktop" / "github-desktop" -> githubdesktop
    if squashed:
        for app, target in apps.items():
            if re.sub(r"[^a-z0-9]", "", app.casefold()) == squashed:
                return app, target
    partial = [
        app for app in apps
        if needle in app.casefold()
        or (len(squashed) >= 3 and squashed in re.sub(r"[^a-z0-9]", "", app.casefold()))
    ]
    if len(partial) == 1:
        return partial[0], apps[partial[0]]
    if len(partial) > 1:
        shown = ", ".join(f'"{app}"' for app in sorted(partial)[:5])
        raise JexterError(f'Several apps match "{name}": {shown}. Be more specific.')
    return _sounds_like_app(needle, apps)


def _sounds_like_app(needle: str, apps: dict[str, str]) -> tuple[str, str] | None:
    """Misheard or misspelled names ('navigot' -> 'Navicat Premium 17'): one clear winner only."""
    if len(re.sub(r"[^a-z]", "", needle)) < 5 or re.search(r"\.[a-z0-9]{2,4}$", needle):
        return None  # too short to guess, or a file name (setup.exe) that must keep its warning
    from .jexter_vocab import _score, app_variants

    ranked = sorted(
        ((max(_score(needle, variant) for variant in app_variants(app)), app) for app in apps),
        reverse=True,
    )
    if not ranked or ranked[0][0] < 0.85:
        return None
    if len(ranked) > 1 and ranked[1][0] >= ranked[0][0] - 0.05:
        return None  # two apps sound equally close: don't guess
    return ranked[0][1], apps[ranked[0][1]]


# ---------------------------------------------------------------- websites
# Handed to the default browser by Windows; BIT itself makes no network call.

_SCHEME = "https" + "://"
_SITES = {
    "gmail": "mail.google.com", "youtube": "youtube.com", "google": "google.com",
    "github": "github.com", "facebook": "facebook.com", "instagram": "instagram.com",
    "tiktok": "tiktok.com", "reddit": "reddit.com", "linkedin": "linkedin.com",
    "twitter": "x.com", "chatgpt": "chatgpt.com",
}
_URL_RE = re.compile(
    r"^(?:https?:/{2})?(?:[a-z0-9-]+\.)+(?:com|org|net|io|co|edu|gov|dev|app|ai|me|tv|info|xyz|us|uk|ph|ca|au|de|fr|jp|ly|gg|so)"
    r"(?::\d+)?(?:[/?#]\S*)?$",
    re.IGNORECASE,
)


def url_for(text: str) -> str | None:
    """A web address ('gmail.com', 'x.org/a') or well-known site name -> full URL."""
    raw = text.strip().strip("\"'").rstrip(".!?,;: ")
    if not raw or " " in raw:
        return None
    site = _SITES.get(raw.casefold())
    if site:
        return _SCHEME + site
    if _URL_RE.match(raw):
        return raw if raw.casefold().startswith(("http:/" + "/", _SCHEME)) else _SCHEME + raw
    return None


def search_url(query: str) -> str:
    """Web search address for the default browser. Hand-encoded: urllib is off limits here."""
    out: list[str] = []
    for ch in " ".join(query.split())[:200]:
        if ch == " ":
            out.append("+")
        elif ch.isascii() and (ch.isalnum() or ch in "-._~"):
            out.append(ch)
        else:
            out.extend(f"%{byte:02X}" for byte in ch.encode("utf-8"))
    return _SCHEME + "www.google.com/search?q=" + "".join(out)


def open_search(query: str) -> str:
    from .jexter import _startfile

    _startfile(search_url(query))
    return f'Searched the web for "{" ".join(query.split())}" in your browser.'


def _list_apps(command: Command) -> CommandResult:
    apps = installed_apps()
    needle = command.target.casefold()
    names = sorted((n for n in apps if needle in n.casefold()), key=str.casefold)
    if not names:
        return CommandResult(True, "No installed apps found." if not needle else f'No apps match "{command.target}".')
    lines = [f"• {name}" for name in names[:_MAX_APPS_SHOWN]]
    if len(names) > _MAX_APPS_SHOWN:
        lines.append(f"…and {len(names) - _MAX_APPS_SHOWN} more. Add a word to filter, e.g. \"list apps adobe\".")
    return CommandResult(True, f"Installed apps ({len(names)}):\n" + "\n".join(lines))


# ---------------------------------------------------------------- keyboard

_MODS = {"ctrl": 0x11, "control": 0x11, "shift": 0x10, "alt": 0x12, "win": 0x5B, "windows": 0x5B}
_NAMED = {
    "enter": 0x0D, "return": 0x0D, "tab": 0x09, "esc": 0x1B, "escape": 0x1B, "space": 0x20,
    "backspace": 0x08, "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
    "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22,
    "=": 0xBB, "-": 0xBD, ",": 0xBC, ".": 0xBE, "/": 0xBF,
}
_EXTENDED = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28}
_KEYUP, _UNICODE, _EXTENDED_FLAG = 0x2, 0x4, 0x1


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t),
    ]


class _MOUSEINPUT(ctypes.Structure):
    # unused, but keeps _INPUT at Windows' 40-byte size (SendInput rejects a short struct)
    _fields_ = [
        ("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t),
    ]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("ki", _KEYBDINPUT), ("mi", _MOUSEINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


def parse_combo(combo: str) -> list[int]:
    """'ctrl+shift+t' -> virtual-key codes, modifiers first. Refuses dangerous combos."""
    parts = [p.strip().casefold() for p in combo.replace(" + ", "+").split("+") if p.strip()]
    if not parts:
        raise JexterError("Tell me which keys to press, for example: hard refresh.")
    if _BLOCKED_KEY_NAMES & set(parts) or any(blocked <= set(parts) for blocked in _BLOCKED_KEYS):
        raise JexterError(f'I won\'t press "{combo}": it can delete things, run commands, or close apps.')
    mods: list[int] = []
    keys: list[int] = []
    for part in parts:
        if part in _MODS:
            mods.append(_MODS[part])
        elif part in _NAMED:
            keys.append(_NAMED[part])
        elif re.fullmatch(r"f(?:[1-9]|1[0-2])", part):
            keys.append(0x6F + int(part[1:]))
        elif re.fullmatch(r"[a-z0-9]", part):
            keys.append(ord(part.upper()))
        else:
            raise JexterError(f'I don\'t know the key "{part}".')
    if not keys and not mods:
        raise JexterError("Tell me which keys to press.")
    return mods + keys


def _send(events: list[tuple[int, int, int]]) -> None:
    """events: (virtual key, scan code, flags). The only place keys reach Windows."""
    user32 = _user32()
    array = (_INPUT * len(events))()
    for i, (vk, scan, flags) in enumerate(events):
        array[i].type = 1  # INPUT_KEYBOARD
        array[i].u.ki = _KEYBDINPUT(vk, scan, flags, 0, 0)
    user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(_INPUT), ctypes.c_int]
    user32.SendInput.restype = wintypes.UINT
    if user32.SendInput(len(events), array, ctypes.sizeof(_INPUT)) != len(events):
        raise JexterError(
            "Windows blocked the keyboard input. An app running as administrator ignores it."
        )


def press_combo(vks: list[int]) -> None:
    flag = lambda vk: _EXTENDED_FLAG if vk in _EXTENDED else 0  # noqa: E731
    down = [(vk, 0, flag(vk)) for vk in vks]
    up = [(vk, 0, flag(vk) | _KEYUP) for vk in reversed(vks)]
    _send(down + up)


def type_text(text: str) -> None:
    data = text.encode("utf-16-le")  # surrogate pairs go as two units, as Windows expects
    events: list[tuple[int, int, int]] = []
    for i in range(0, len(data), 2):
        code = int.from_bytes(data[i:i + 2], "little")
        events += [(0, code, _UNICODE), (0, code, _UNICODE | _KEYUP)]
    _send(events)


def _focus(title: str) -> None:
    focus_window(title)
    time.sleep(_FOCUS_DELAY)


# ---------------------------------------------------------------- browser

_BROWSER_TITLE = re.compile(
    r"(google chrome|microsoft edge|mozilla firefox|brave|opera|vivaldi)(?:\s+-\s+[^-]+)?$"
)
# action -> key combo. "reopen tab" is Ctrl+Shift+T (restores the last closed tab);
# "hard refresh" is Ctrl+Shift+R.
_BROWSER_KEYS = {
    "new tab": "ctrl+t",
    "close tab": "ctrl+w",
    "reopen tab": "ctrl+shift+t",
    "next tab": "ctrl+tab",
    "previous tab": "ctrl+shift+tab",
    "refresh": "f5",
    "hard refresh": "ctrl+shift+r",
    "back": "alt+left",
    "forward": "alt+right",
    "new window": "ctrl+n",
    "incognito": "ctrl+shift+n",
    "history": "ctrl+h",
    "downloads": "ctrl+j",
    "zoom in": "ctrl+=",
    "zoom out": "ctrl+-",
    "reset zoom": "ctrl+0",
    "find": "ctrl+f",
    "address bar": "ctrl+l",
}
_BROWSER_SYNONYMS = {
    "new tab": ("open new tab", "open a new tab", "create tab", "create new tab"),
    "close tab": ("close this tab", "close current tab", "close the tab"),
    "reopen tab": (
        "reopen closed tab", "reopen last tab", "reopen previous tab", "reopen closed tabs",
        "reopen previous tabs", "restore tab", "restore closed tab", "restore last tab",
        "undo close tab", "open closed tab", "open previous tab", "open previously closed tab",
    ),
    "next tab": ("switch tab", "tab right"),
    "previous tab": ("prev tab", "tab left"),
    "refresh": ("reload", "reload page", "refresh page"),
    "hard refresh": ("hard reload", "force refresh", "force reload"),
    "back": ("go back", "page back"),
    "forward": ("go forward", "page forward"),
    "new window": ("open new window", "open a new window"),
    "incognito": ("new incognito window", "open incognito", "private window", "new private window"),
    "history": ("open history", "show history", "browser history"),
    "downloads": ("open downloads", "show downloads", "browser downloads"),
    "find": ("find in page",),
    "address bar": ("focus address bar", "url bar"),
}
_BROWSER_PHRASES = {
    phrase: action
    for action, extras in _BROWSER_SYNONYMS.items()
    for phrase in (action, *extras)
} | {action: action for action in _BROWSER_KEYS}
_TAB_N_RE = re.compile(r"^(?:switch\s+to\s+|go\s+to\s+)?tab\s+(\d)$")
_SEARCH_RE = re.compile(r"^(?:search(?:\s+for)?|google|browse|visit)\s+(.+)$", re.IGNORECASE)


def find_browser_title() -> str:
    for window in list_open_windows():
        title = window.title.replace("\u200b", "").casefold()
        if _BROWSER_TITLE.search(title):
            return window.title
    raise JexterError('No browser window is open. Say "open chrome" or "open edge" first.')


def _run_browser(command: Command) -> CommandResult:
    title = find_browser_title()
    _focus(title)
    action = command.target
    if action == "search":
        query = command.text
        if not query or len(query) > _MAX_TYPED:
            raise JexterError("Give me something to search for (up to 500 characters).")
        press_combo(parse_combo(_BROWSER_KEYS["address bar"]))
        time.sleep(0.2)
        type_text(query)
        press_combo(parse_combo("enter"))
        return CommandResult(True, f'Searched "{query}" in the browser.')
    if action == "tab":
        number = int(command.text)
        press_combo(parse_combo(f"ctrl+{number}"))
        return CommandResult(True, f"Switched to tab {number}.")
    press_combo(parse_combo(_BROWSER_KEYS[action]))
    return CommandResult(True, f"Browser: {action}.")


# ---------------------------------------------------------------- PowerShell opened by BIT
# Typing into a shell is allowed ONLY into a window BIT started itself (its title starts
# with _SHELL_PREFIX), never into any other shell, and the UI asks first with the exact text.
# The denylist below is a safety net, not a sandbox: the confirmation is the real control.

_SHELL_PREFIX = "BIT PowerShell"
_SHELL_BLOCKED = re.compile(
    r"\b(?:remove-\w+|rm|rmdir|rd|del|erase|format|format-volume|clear-disk|diskpart|shutdown|"
    r"restart-computer|stop-computer|stop-process|taskkill|kill|set-executionpolicy|"
    r"invoke-expression|iex)\b|reg\s+delete|git\s+(?:clean|reset\s+--hard)|--force\b|-delete\b",
    re.IGNORECASE,
)
_last_shell: str | None = None  # ponytail: newest shell wins; per-window targeting if you run several
_SHELL_CLASSES = {"ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS"}  # conhost, Windows Terminal
_DEFAULT_LAUNCHERS = {"claude code": "claude", "opencode": "opencode"}


def launchers() -> dict[str, str]:
    """Spoken name -> command typed into the shell. Edit launchers.json in BIT's data folder:
    {"claude code": "claude", "opencode": "headroom wrap opencode -- --auto"}."""
    table = dict(_DEFAULT_LAUNCHERS)
    try:
        from .jexter_downloads import data_dir

        data = json.loads((data_dir() / "launchers.json").read_text(encoding="utf-8"))
        if isinstance(data, dict):
            table.update(
                {str(k).casefold().strip(): str(v).strip() for k, v in data.items() if str(k).strip() and str(v).strip()}
            )
    except (OSError, ValueError):
        pass
    return table


def _window_class(handle: int) -> str:
    try:
        user32 = _user32()
        user32.GetClassNameW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int]
        buffer = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(handle, buffer, 256)
        return buffer.value
    except (JexterError, OSError, ctypes.ArgumentError):
        return ""


def _shell_folder(spec: str) -> Path:
    if " ".join(spec.casefold().split()) in _HERE_WORDS:
        folder = last_folder()
        if folder is None:
            raise JexterError("Which folder? Open one first, or say the folder name.")
        return folder
    return resolve_folder(spec)


def _run_shell(command: Command) -> CommandResult:
    global _last_shell
    folder = _shell_folder(command.target)
    title = f"{_SHELL_PREFIX} - {folder.name or folder}".replace("'", "")
    try:
        subprocess.Popen(
            ["powershell.exe", "-NoLogo", "-NoExit", "-Command",
             f"$Host.UI.RawUI.WindowTitle = '{title}'"],
            cwd=str(folder), creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0),
        )
    except OSError as exc:
        raise JexterError(f"Couldn't start PowerShell: {exc.strerror or exc}") from exc
    for _ in range(30):  # wait up to ~3 s for the window to exist
        time.sleep(0.1)
        if any(w.title == title for w in list_open_windows()):
            break
    else:
        raise JexterError("PowerShell started, but I couldn't find its window to control.")
    time.sleep(0.8)  # ponytail: fixed wait for the prompt; poll if a slow profile eats keystrokes
    _last_shell = title
    return CommandResult(True, f'Started PowerShell in "{folder}".')


def _run_shell_type(command: Command) -> CommandResult:
    text = command.text.strip()
    if not text:
        raise JexterError("Tell me what to type, for example: type git status there.")
    if len(text) > _MAX_TYPED or any(ord(ch) < 32 for ch in text):
        raise JexterError(f"One line only, up to {_MAX_TYPED} characters.")
    if blocked_reason(text) or _SHELL_BLOCKED.search(text):
        raise JexterError("I won't type that into a shell: it looks destructive. Do it yourself.")
    everything = list_open_windows()
    mine = [w for w in everything if w.title.startswith(_SHELL_PREFIX)]
    others = [w for w in everything if w not in mine and _window_class(w.handle) in _SHELL_CLASSES]
    if not mine and not others:
        raise JexterError(
            'No PowerShell or terminal window is open. Say "start powershell in <folder>" first.'
        )
    if not mine and len(others) > 1:
        shown = ", ".join(f'"{w.title}"' for w in others[:4])
        raise JexterError(
            f"Several terminals are open: {shown}. Close the extras, or start one with "
            '"start powershell in <folder>" and I will use that.'
        )
    windows = mine or others  # a PowerShell BIT started wins over any other terminal
    window = next((w for w in windows if w.title == _last_shell), windows[0])
    _focus(window.title)
    if _user32().GetForegroundWindow() != window.handle:
        raise JexterError("Couldn't bring that PowerShell to the front, so I typed nothing.")
    type_text(text)
    press_combo(parse_combo("enter"))
    return CommandResult(True, f'Typed and ran "{text}" in {window.title}.')


# ---------------------------------------------------------------- parse + execute

_APPS_WORDS = {
    "apps", "installed apps", "list apps", "show apps", "list installed apps",
    "show installed apps", "what apps are installed", "what apps do i have",
    "list programs", "show programs", "installed programs", "list applications",
}
_APPS_FILTER_RE = re.compile(
    r"^(?:(?:list|show|find|search)\s+(?:installed\s+)?(?:apps?|programs?|applications?))\s+(.+)$"
)
_SHELL_RE = re.compile(
    r"^(?:open|start|launch|run)\s+(?:(?:a|an|the|new)\s+)*(?:powershell|power\s+shell|terminal|shell)"
    r"(?:\s+window)?(?:\s+(?:in|at|under|inside|from|on)\s+(.+)|\s+(there|here))$",
    re.IGNORECASE,
)
_LAUNCH_RE = re.compile(
    r"^(?:start|run|launch|open)\s+(?:the\s+)?(.+?)(?:\s+(?:there|in\s+(?:that|the|this)\s+"
    r"(?:power\s?shell|shell|terminal)))?$",
    re.IGNORECASE,
)
_SHELL_TYPE_RES = (
    re.compile(r"^(?:start|run|launch|execute|type|open)\s+.+?\s+(?:there\s+)?by\s+typing\s+(.+)$", re.IGNORECASE),
    re.compile(
        r"^(?:type|run|execute|enter)\s+(.+?)\s+(?:there|in\s+(?:that|the|this|it)"
        r"(?:\s+(?:power\s?shell|shell|terminal))?|in\s+(?:power\s?shell|shell|terminal))$",
        re.IGNORECASE,
    ),
)
_LEARN_RE = re.compile(
    r"^(?:learn|scan|rescan|refresh|update|study)\s+(?:(?:my|this|the)\s+)?"
    r"(?:pc|computer|machine|laptop|apps|software|programs|installed\s+(?:apps|software|programs))$",
    re.IGNORECASE,
)
_KNOW_RE = re.compile(
    r"^(?:what\s+do\s+you\s+know(?:\s+about\s+(?:my\s+)?(?:pc|computer|machine))?|"
    r"what\s+have\s+you\s+learned|show\s+(?:me\s+)?what\s+you\s+know|what\s+do\s+you\s+remember)$",
    re.IGNORECASE,
)
_TEACH_RES = (
    re.compile(r"^(?:remember|learn)\s+(?:that\s+)?(.+?)\s+(?:means|is\s+actually|stands\s+for)\s+(.+)$", re.IGNORECASE),
    re.compile(r"^when\s+i\s+say\s+(.+?)\s+i\s+(?:mean|want)\s+(.+)$", re.IGNORECASE),
)


def parse_control(raw: str) -> Command | None:
    """Return a control command for the line, or None when it isn't one."""
    simple = " ".join(raw.casefold().split()).rstrip(".!?,;: ")
    if simple in _APPS_WORDS:
        return Command("apps", "", raw)
    match = _APPS_FILTER_RE.match(simple)
    if match:
        return Command("apps", match.group(1).strip(), raw)
    action = _BROWSER_PHRASES.get(simple)
    if action:
        return Command("browser", action, raw)
    match = _TAB_N_RE.match(simple)
    if match and match.group(1) != "0":
        return Command("browser", "tab", match.group(1))
    squashed = " ".join(raw.split()).rstrip(".!?,;: ")
    if _LEARN_RE.match(squashed):
        return Command("learn", "", raw)
    if _KNOW_RE.match(squashed):
        return Command("machine", "", raw)
    for pattern in _TEACH_RES:
        match = pattern.match(squashed)
        if match:
            return Command("teach", match.group(1).strip(), match.group(2).strip())
    match = _SHELL_RE.match(squashed)
    if match:
        return Command("shell", (match.group(1) or match.group(2)).strip().strip("\"'"), raw)
    match = _LAUNCH_RE.match(squashed)  # "start claude code": a named launcher, checked first
    if match:
        table = {re.sub(r"[^a-z]", "", k.casefold()): v for k, v in launchers().items()}
        typed = table.get(re.sub(r"[^a-z]", "", match.group(1).casefold()))
        if typed:
            return Command("shell_type", "", typed)
    for pattern in _SHELL_TYPE_RES:
        match = pattern.match(squashed)
        if match:
            return Command("shell_type", "", match.group(1).strip().strip("\"'"))
    goto = re.match(r"^(?:go\s+to|navigate\s+to)\s+(.+)$", raw.strip(), re.IGNORECASE)
    if goto and url_for(goto.group(1)):
        return Command("open", goto.group(1).strip(), raw)
    match = _SEARCH_RE.match(" ".join(raw.split()).rstrip(".!?"))
    if match and url_for(match.group(1)):
        return Command("open", match.group(1).strip(), raw)
    if match:
        return Command("browser", "search", match.group(1).strip().strip("\"'"))
    return None


def execute(command: Command) -> CommandResult:
    """Run a control command. May raise JexterError/OSError; execute_command reports them."""
    if command.kind == "blocked":
        return CommandResult(False, command.text)
    if command.kind == "apps":
        return _list_apps(command)
    if command.kind == "browser":
        return _run_browser(command)
    if command.kind in {"learn", "machine", "teach"}:
        from . import jexter_machine

        if command.kind == "learn":
            profile = jexter_machine.learn()
            return CommandResult(
                True,
                f"Learned this PC: {len(profile['apps'])} apps and {len(profile['folders'])} folders. "
                'Say "what do you know" to see them.',
            )
        if command.kind == "machine":
            return CommandResult(True, jexter_machine.summary())
        return CommandResult(True, jexter_machine.add_alias(command.target, command.text))
    if command.kind == "shell":
        return _run_shell(command)
    if command.kind == "shell_type":
        return _run_shell_type(command)
    return CommandResult(False, "I don't know that command yet.")
