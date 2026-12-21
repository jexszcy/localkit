# Setting up LocalKit

LocalKit is a local-only Windows desktop app (Python + PySide6). **It needs no accounts, API keys, tokens, or
`.env` file**, and nothing here ever asks you to paste a secret. If you only want to use it, download
`LocalKit.exe` from the [Releases](../../releases) page and double-click it. The rest of this file is for
running it from source, testing it, and building the exe.

## Requirements

- Windows 10 or 11 (the app uses Windows-only features: the registry, Start Menu, `SendInput`).
- Python **3.11 or newer** on your PATH (`python --version`).
- About 1 GB of disk space for the virtual environment.
- No internet is needed at runtime. Internet is only used by `pip install`, and by BIT's optional voice and
  brain downloads, which the app asks you to approve first.

## Quick start (PowerShell, from the repository root)

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe run.py
```

`requirements.txt` has only what the app needs to run (PySide6, pypdf). `requirements-dev.txt` adds PyInstaller
and Pillow, which are only needed to build the exe.

## Check that it works

```powershell
$env:QT_QPA_PLATFORM = "offscreen"      # lets the UI tests run without a visible window
.\.venv\Scripts\python.exe -m unittest discover -s tests -t .
Remove-Item Env:QT_QPA_PLATFORM
```

All tests should pass. They use temporary folders and mocks: they never delete real files, uninstall apps, run
Windows repair tools, open the microphone, or use the network.

## Build the exe (optional)

Close any running `LocalKit.exe` first (a running exe is locked), then:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build.ps1
```

This runs the tests, builds `dist\LocalKit.exe` with PyInstaller, and runs the packaged `--self-check` and
`--smoke-test`. Add `-SkipTests` to skip the source test run.

## Configuration and secrets

| What | Where | Needed? |
| --- | --- | --- |
| API keys, tokens, `.env` | nowhere | Not used by this app. |
| `.claude/settings.local.json` | your machine only | Optional. Only configures your own AI coding tool. Copy `.claude/settings.local.example.json` and fill in the `<placeholders>`, or skip it. |
| App data (notes, undo history, BIT downloads) | `%LOCALAPPDATA%\ProjectHub\` | Created automatically. Never inside the repo. |

`.gitignore` already excludes secrets (`.env*`, keys, certificates), `*.local.*` files, `.claude/` state,
databases, logs, models, and build output. **Do not commit anything from `%LOCALAPPDATA%\ProjectHub`.**
The folder is still named `ProjectHub` on purpose, so data from earlier versions stays in place.

## License

LocalKit is proprietary and source-available (see [LICENSE](LICENSE)): you may run the released exe and read the
code. You may not reuse, modify, or redistribute the code unless the owner has added you as a collaborator or
given you written permission. Running it from source for your own testing is fine; building your own project from
it is not. To ask for a license or to contribute, email jextertomas@gmail.com (details in the README).

## Rules for contributors (and AI assistants)

- Keep the app local-only: no network calls, accounts, telemetry, or URL literals in the source. The one exception
  is `core/jexter_downloads.py`, and `tests/test_offline.py` enforces this.
- Use only the standard library, PySide6 (QtCore, QtGui, QtWidgets) and pypdf. Report any new dependency before
  adding it.
- Read `AGENTS.md` before changing anything: it lists the safety rules for the Storage Cleaner, Machine
  Optimizer, and BIT, plus the versioning rule (bump `MAJOR.MINOR.PATCH` in `src/project_hub/__init__.py` and
  `pyproject.toml` before every release).
- After any change under `src/`, run the tests and rebuild.

## One prompt for an AI assistant

Paste this into Claude Code, Codex, Cursor, or any coding agent opened in the cloned repository:

```text
Set up LocalKit on this Windows PC from source. Follow SETUP.md in this repository exactly.
1. Check that Python 3.11+ is installed (python --version). If it is not, stop and tell me; do not install it yourself.
2. Create a virtual environment at .venv and install requirements-dev.txt with that environment's pip.
3. Run the unit tests with QT_QPA_PLATFORM=offscreen and report the pass/fail counts.
4. Launch the app with .\.venv\Scripts\python.exe run.py and confirm the window opens.
Rules: this app needs no API keys or secrets, so do not ask me for any and do not create a .env file. Never commit or
print anything from .claude/, %LOCALAPPDATA%, or any *.local.* file. Do not run Machine Optimizer tasks, uninstall apps,
or delete files while testing; the test suite already covers them with mocks. Do not build the exe or push to git unless
I ask. If a step fails, show me the exact error and the command that produced it instead of guessing a fix.
```

## Troubleshooting

- **`python` is not recognized**: install Python 3.11+ from python.org and tick "Add python.exe to PATH".
- **`pip install` fails on PySide6**: update pip (`python -m pip install --upgrade pip`) and make sure you are on
  64-bit Python.
- **Build says the exe is in use**: close LocalKit (check Task Manager for `LocalKit.exe`) and run it again.
- **Machine Optimizer asks for permission**: that is the Windows administrator prompt for DISM, SFC, and drive
  checks. Declining it only skips those steps.
