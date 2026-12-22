<!-- headroom:rtk-instructions -->
# RTK (Rust Token Killer) - Token-Optimized Commands

When running shell commands, **always prefix with `rtk`**. This reduces context
usage by 60-90% with zero behavior change. If rtk has no filter for a command,
it passes through unchanged — so it is always safe to use.

## Key Commands
```bash
# Git (59-80% savings)
rtk git status          rtk git diff            rtk git log

# Files & Search (60-75% savings)
rtk ls <path>           rtk read <file>         rtk grep <pattern>
rtk find <pattern>      rtk diff <file>

# Test (90-99% savings) — shows failures only
rtk pytest tests/       rtk cargo test          rtk test <cmd>

# Build & Lint (80-90% savings) — shows errors only
rtk tsc                 rtk lint                rtk cargo build
rtk prettier --check    rtk mypy                rtk ruff check

# Analysis (70-90% savings)
rtk err <cmd>           rtk log <file>          rtk json <file>
rtk summary <cmd>       rtk deps                rtk env

# GitHub (26-87% savings)
rtk gh pr view <n>      rtk gh run list         rtk gh issue list

# Infrastructure (85% savings)
rtk docker ps           rtk kubectl get         rtk docker logs <c>

# Package managers (70-90% savings)
rtk pip list            rtk pnpm install        rtk npm run <script>
```

## Rules
- In command chains, prefix each segment: `rtk git add . && rtk git commit -m "msg"`
- For debugging, use raw command without rtk prefix
- `rtk proxy <cmd>` runs command without filtering but tracks usage
<!-- /headroom:rtk-instructions -->

## Project rule: local-focused and standalone

ToolKits (formerly LocalKit and Project Hub; the exe name `LocalKit.exe` (also the updater asset), data folder `%LOCALAPPDATA%\ProjectHub`, and package name `project_hub` keep the old name on purpose so saved data stays put) is a local-focused, standalone desktop project. Keep it that way as much as possible.

- Every project must run locally on this PC: no network calls, accounts, cloud, telemetry, downloads, external services, or outside tools.
- Prefer Python's standard library first, then dependencies already bundled in the app (PySide6 QtCore/QtGui/QtWidgets, pypdf), then in-app Qt UI instead of OS dialogs or external programs.
- If a future project needs an external package, library, executable, tool, service, or process, report it clearly before adding it: what it is, why it is needed, and its cost/risk (install, licensing, network use, maintenance). Never add it silently or assume it is available. If a feature cannot be built without an outside dependency, leave it out and explain why.
- When adding a project, keep `tests/test_offline.py` guardrails, `--self-check`/`--smoke-test`, tests, and `README.md` in sync.

## Look and motion

Flat design, documented in `DESIGN.md` (context in `PRODUCT.md`): white surfaces, `#F4F5F9` sidebar, `#171A33` text, `#E6E8F0` hairlines, yellow `#F5C518` primary, indigo `#4A44D6` selection/focus; change colours in `ui/theme.py` only. Navigation is `ui/sidebar.py`; page headers come from `widgets.project_bar`. No shadows, nested cards, or small labels above headings. Set button weight with the `role` property (`primary`, `ghost`, `danger`, `dangerSolid`), never an inline stylesheet. All motion is in `ui/motion.py` (Qt Core/Gui/Widgets only): use `AnimatedButton` instead of `QPushButton` and `AnimatedStack` instead of `QStackedWidget` in new UI. For work that runs in the background call `button.begin()` when it starts and `button.finish(ok)` when it ends (or `set_feedback("auto")` for instant actions). Motion must stay off when `motion.enabled()` is false (offscreen tests, Windows animations off).

## File conversion and Microsoft Word

`core/office.py` drives the installed Word through a fixed PowerShell script (the one outside program the converter uses; owner asked for layout-true conversion). Rules to keep: paths travel in environment variables, never in the script; source opens read-only with macros disabled; only a `/automation` Word that this run started may ever be killed; without Word the choice must say "text only". Tests and `--self-check` set `LOCALKIT_NO_OFFICE=1` and never start Office. Excel is deliberately not automated (an unactivated Office blocks it with a wizard).

## Optional app update

`core/updater.py` (network, second module allowed beside `jexter_downloads.py`), `ui/update_banner.py`, checkbox on `ui/home_page.py`, started from `MainWindow.start_update_check()` (never in `--smoke-test`). Owner-approved: optional, silent when offline. Rules to keep:
- Offer only a newer, non-draft/pre-release SemVer whose exe asset is under `ASSET_PREFIX` and has a SHA-256 (asset `digest` or `LocalKit.exe.sha256`); download only through `jexter_downloads.download_file` (size + checksum). Never auto-install without the user's click.
- Swap = rename running exe to `.old`, move `.new` in, roll back on failure; relaunch with `PYINSTALLER_RESET_ENVIRONMENT=1`. No helper scripts, no shell.
- Releases must attach `LocalKit.exe` (and optionally `LocalKit.exe.sha256`); GitHub's asset digest covers it otherwise. Tests never touch the network (inject `fetch`).

## BIT control layer (apps, browser, PowerShell typing)

Implemented in `src/project_hub/core/jexter_control.py` (stdlib + `ctypes`/`SendInput`, no deps). Hooked into `core/jexter.py`: `parse_command` checks `blocked_reason` first, then `parse_control`; `execute_command` dispatches kinds in `jexter_control.KINDS` (`apps`, `browser`, `blocked`, `shell`, `shell_type`, `learn`, `machine`, `teach`); `open` falls back to Start Menu shortcuts via `find_app`. Tests: `tests/test_jexter_control.py`. User-facing docs: README "BIT" section.

Rules to keep:
- **Never allow destructive actions**: delete/remove/wipe/format/uninstall/kill/shutdown/restart/sign out/empty/clear, Delete key, Alt+F4, Win+R, Win+X, the Run box. Extend `_BLOCKED_*` in `jexter_control.py`, never loosen them.
- **Removed on purpose (owner request)**: mouse movement/click/scroll, generic `press/trigger keys`, and `type <text> in <window>` are gone (`mouse`, `keys`, `type` are not in `jexter_control.KINDS`). Do not add them back. `_MOUSEINPUT` stays in the `_INPUT` union only to keep the Windows struct at 40 bytes for `SendInput`.
- **Shell typing is allowed in exactly one case** (owner-approved, widened once): `shell_type` into a PowerShell/terminal window (one BIT started, title prefix `BIT PowerShell`, preferred; otherwise the single open console/Windows Terminal window found by window class, never a guess between several), always behind a confirmation showing the exact text, single line, `_SHELL_BLOCKED` denylist applied, and only if the window really reached the foreground. `shell`/`shell_type` live in `jexter_control.KINDS`, so the brain still cannot reach them. Launchers ("start claude code") are just named `shell_type` commands (`launchers()`, optional `launchers.json` in the data folder) and go through the same confirmation.
- Voice vocabulary (`core/jexter_vocab.py`) only rewrites spoken text before parsing; typed text is never corrected. App history (`opened_apps.json`) is written by the UI layer, not core, so core tests never touch real user data.
- The local brain must NOT reach control kinds: `_ALLOWED_KINDS` in `core/jexter_brain.py` stays limited to open/focus/close/list_windows/lock/screenshot/help/find/web (a test enforces it). The brain may emit one `SAY:` line plus 1–5 `CMD:` lines; invalid/over-limit plans are dropped entirely while any `SAY:` reply is kept. Chatty inputs route to the brain with the original raw text when ready; `_run_plan(announce=False)` skips step/finish noise after a brain reply. Wake phrases include `good morning/day/afternoon/evening bit`.
- Installed apps = `Get-StartApps` (desktop + Store, launched via `shell:AppsFolder\\<AppID>`) plus Start Menu `.lnk` scan, cached per session. Not found -> "doesn't look installed" error. Web addresses/known sites (`url_for`) go to the default browser; the `https` scheme is built by concatenation so `tests/test_offline.py` (no URL literals) still passes.
- Reopen closed tab = Ctrl+Shift+T; hard refresh = Ctrl+Shift+R.
- Adding a command: update parser, `HELP_TEXT`, `--self-check` in `selfcheck.py`, tests, README.

## Cleaner (permanent delete + uninstall)

`core/cleaner_safety.py` (what may never be listed or deleted), `cleaner_files.py`, `cleaner_apps.py`, `ui/cleaner_page.py`. Rules to keep:
- Deleting is permanent by design (no Recycle Bin). It must always go through `ConfirmDialog` (exact list + acknowledge checkbox, Cancel is default) and `cleaner_safety.refusal()` again inside `hard_delete`. Never add a path that skips either.
- Only ever add to `protected_trees`/`protected_exact`/`_SENSITIVE_*`/`_PROTECTED_NAME`/`_GENERIC_FOLDER_NAMES`, never loosen them. Leftover deletion happens only after a successful uninstall and only for exact-name folders in the app-data roots or the related install folder (`_related`).
- Links/junctions are never followed. Tests that delete use temp folders and the `fake_pc()` environment; never point a test at real user folders.
- Registry access is read-only (`winreg`); no registry edits.

## PDF, image, rename, duplicate, and password tools

`core/{pdf_tools,image_tools,renamer,duplicates,passwords}.py`, their `ui/*_page.py`, all built on `ui/tool_page.py`. Rules to keep:
- PDF and image tools only write new files (`converter.unused_path`); never modify or overwrite a source.
- Duplicate Finder deletes only through `ConfirmDialog` + `cleaner_files.hard_delete`, and only after `duplicates.safe_to_delete` re-reads the files (an identical copy must stay).
- Renamer never auto-resolves a clash and keeps its undo journal in `rename-undo`, apart from the Organizer's.
- Passwords are never stored or logged.

## Machine Optimizer

`core/optimizer.py`, `ui/optimizer_page.py`; elevated helper is `LocalKit.exe --optimizer-worker <run id>` (see `__main__.py`). Rules to keep:
- Tasks come only from the fixed `TASKS` list. The helper reads task ids from a job file and ignores anything not in `TASKS` and `admin`; never pass free text or paths to it or to a shell.
- Cache cleaning goes only through `clean_folder` and `clean_specs` (fixed folders, `_valid_root`, no links, own `_MEI` folder skipped). Add folders only for pure caches. Never settings, registry, services, startup items, or user documents.
- Commands use full System32 paths, no shell, no network (DISM keeps `/LimitAccess`), and nothing that schedules repairs at reboot (`chkdsk` stays `/scan`, never `/f` or `/r`).
- Tests never run the real tools or touch real folders: use `fake_pc()` and mock `run_command`/`is_admin`.

## License

The project is proprietary and source-available (`LICENSE`): not open source. Never replace it with an open-source license, never copy code in from other projects without checking its license allows that, and keep the "license request" contact in `README.md`/`LICENSE` in sync. Only collaborators the owner adds may reuse or contribute code.

## Versioning and releases

Semantic versioning, `MAJOR.MINOR.PATCH`, first release **v1.0.0**. The version lives in two places that must match (`tests/test_version.py` enforces it): `src/project_hub/__init__.py` (`__version__`, shown in the app) and `pyproject.toml`. Git tags and GitHub releases are `v<version>`.

Every push that is released to the GitHub repository must bump the version first, based on what changed since the last release:
- **MAJOR**: breaking change (saved data or settings that old versions can't read, a removed project or feature, a changed data folder).
- **MINOR**: new backward-compatible feature (a new project, new page, new capability).
- **PATCH**: bug fix, UI polish, wording, docs, or internal change with no new feature.
When several kinds of change are in one release, use the highest. Never release the same version twice, and never reuse a tag. A release means: bump both version spots, run the tests, rebuild `dist\LocalKit.exe` (`scripts\build.ps1`), commit, tag `v<version>`, push, and create the GitHub release with the exe attached. Do the push and release only when the user asks for it.

## Build and test (the user runs `dist\LocalKit.exe`, not source)

After ANY change to `src/`, rebuild so the exe matches: close the running `LocalKit.exe` first (it locks the file), then `powershell -ExecutionPolicy Bypass -File scripts\build.ps1`. It runs tests, PyInstaller, and the packaged `--self-check`/`--smoke-test`. Tests only: `.\.venv\Scripts\python.exe -m unittest discover -s tests -t .`

## Agent compatibility

Claude Code reads `CLAUDE.md` (imports this file); opencode reads this `AGENTS.md` natively. Keep project notes here only.
