# ToolKits

A local-only Windows desktop hub for small productivity tools, built with Python and PySide6.
It opens on a project menu and ships thirteen projects: **Files Organizer**, **Rich Notes**, **File Converter**, **Archive Manager**, **PDF Tools**, **Image Tools**, **Bulk Renamer**, **Duplicate Finder**, **Password Generator**, **Storage Cleaner**, **Machine Optimizer**, **Hardware Monitor**, and **Local AI Assistant BIT** (a prototype). A sidebar lists every tool in groups (Files, Documents and media, This PC, Extras), so you can switch tools in one click; below a 1180 px window it shrinks to icons with tooltips. `Ctrl+K` or `Alt+Left` returns to **All tools**, which has a **Find a tool** box (`Ctrl+F`, Enter opens the first match) and one clickable row per tool. Unsaved notes are saved before another tool opens. A tool that is still working carries on while you use another, and shows its confirmation when you return to it.
Files and folders are listed with colored, per-kind icons (with a gray default for unrecognized files) everywhere you browse or preview them. Double-clicking a file in any in-app browser, file list, or saved-path field opens it with its Windows-associated app; if no app is set up for that file type or the file is gone, a clear message explains why.

Nothing in this app connects to a network while you use it: no accounts, cloud sync, telemetry, update checks, or background downloads. The one exception is **BIT's optional local voice and brain setup**, which downloads pinned engines and models only after you approve each one; after that, everything runs on this PC too.

## Local-first ground rules

This is a local-focused, standalone project: features should run entirely on this PC without accounts, network access, external services, or outside tools whenever possible.

- Prefer Python's standard library first, then dependencies already bundled in the app (`PySide6` + `pypdf`), then in-app Qt UI instead of OS dialogs, shell commands, or external programs.
- Do not add network calls, accounts, cloud sync, telemetry, downloads, or online dependencies. The only exceptions are `core/jexter_downloads.py`, which fetches pinned, checksum-verified voice and local brain files after the user approves the download, and `core/updater.py`, the optional update check (see **Optional app update**); no other module may use networking or embed URLs.
- Anything a future project needs beyond what is already local and bundled — an external package, library, executable, tool, service, or process — must be reported before it is added: say what it is, why it is needed, and its cost/risk (install, licensing, network use, maintenance). Never add it silently or assume it is available.
- If a feature cannot be built locally with what is available, say so and leave it out instead of pulling in an outside dependency. RAR/7z and password-protected archives are unsupported for this reason.

When adding projects, update the offline guardrails, self-check, and docs as described in **Offline guarantee** and **Adding a future project** below.

## Run

- Packaged app: `dist\LocalKit.exe` (double-click; no Python or install needed). New to the repo? See [SETUP.md](SETUP.md) for running from source, tests, and building.
- From source (after setup below): `.\.venv\Scripts\python.exe -m project_hub`

## Files Organizer

1. Open **Files Organizer** from the home menu and click **Browse folder…** (`Ctrl+O`). An in-app folder browser opens: use **Up**, **This PC**, and the Home/Documents/Desktop/Downloads shortcuts to navigate, or click a folder to preview its files and folders on the right before choosing it. Double-click a folder or press Enter to open it, then click **Choose "<folder>"**. Double-click a file in the preview to open it in its Windows app. Cancel or `Esc` returns to the organizer without changing anything.
2. Review the folder contents on the left and the proposed moves on the right. Double-click a file in either list to open it in its app; nothing moves while previewing.
   - Type in **Search this folder and subfolders…** (or press `Ctrl+F`) to search the folder and its whole subfolder tree live. Nested matches show their relative path (e.g. `Invoices\2026\receipt.pdf`). Every word must match, in any order and any case; words can match the name, folder path, kind (e.g. `folder`, `documents`, `images`), size (`12 KB`), modified date (`2026-12`), or file extension. Matching text is highlighted in the table, and the summary shows `N of M shown`. The tree is scanned in the background with a **Searching subfolders…** loading state, so typing stays responsive and results match the latest query as soon as the scan finishes. Hidden/system items and links are skipped, and a scan stops after 10,000 items (closest folders first). Clear the box or change folders to show everything again. Search only filters the list; the plan and Organize still apply only to loose files directly inside this folder.
3. Pick a grouping method:
   - **Content & meaning (local)** — reads text inside files on this PC and groups by topic (invoices, contracts, resumes, recipes, reports, and more).
   - **File type** — Documents, Spreadsheets, Images, Audio, Video, and so on.
   - **File extension** — one folder per exact extension (`.tar.gz` counts as one).
   - **File name (A–Z)** — folders by first letter, digit (`0-9`), or symbol (`#`).
   - **Date modified (year–month)** — for example `2026-12`.
   - **File size** — five size bands from under 100 KB to 100 MB and over.
4. Click **Organize**, confirm, and the files move. **Undo last** (top right, `Ctrl+Z`) restores the batch.

### What content grouping can and cannot do

- It is a purely local, rule-based text classifier with built-in keyword profiles (16 topic groups plus format fallbacks). It is not an LLM or a downloaded model, so grouping quality depends on the words actually inside the file.
- Text is extracted locally from plain text/markdown/CSV/JSON/XML/log-style files, HTML, RTF, PDF, DOCX/XLSX/PPTX, ODT/ODS/ODP, EPUB, and EML. pypdf is bundled for PDFs.
- Files with no readable text (images, audio, video, archives, binaries, scanned PDFs, encrypted/corrupt files) fall back to their broad file type, e.g. `Images`, `Audio`, `Archives & Backups`. The preview shows the reason for every move.
- There is no OCR and no legacy binary Office parsing (`.doc`, `.xls`, `.ppt` fall back to format groups).
- A file name alone never decides a content group; only extracted text does (`README.md` lands in `Documents`, not a content topic).

### Safety rules

- Only **loose files directly inside the chosen folder** are moved. Existing subfolders stay where they are and their contents are untouched.
- Hidden/system files, dotfiles, links, and special items are skipped and never moved.
- Name clashes never overwrite anything: targets become `name (1).ext`, `name (2).ext`, and are re-checked again at apply time. A file blocking a destination folder name is left in place and reported.
- Drive roots and the Windows system folder are refused.
- Each apply writes an undo journal to `%LOCALAPPDATA%\ProjectHub\undo`. If the journal cannot be saved, the moves are rolled back.
- Undo first checks every file in the batch. If any original name is occupied or a moved file is missing, undo refuses without moving anything. Folders created by the batch are removed on undo only if they are empty; pre-existing folders are kept.
- Moving a batch to another drive is not attempted: files are moved with `os.rename` within the selected folder. If Windows denies a rename (file open in another program), that file stays put and is reported; the rest still move and remain undoable.

## Rich Notes

1. Open **Notes** from the home menu. The left panel lists your notes, newest first, with search at the top.
2. Click **New note** (or `Ctrl+N`), type a title, and write in the editor body. Use **Undo**/**Redo** or `Ctrl+Z`/`Ctrl+Y`.
3. Formatting options in the toolbar:
   - **Normal text / Heading 1 / Heading 2** paragraph styles.
   - **Bold** (`Ctrl+B`), **Italic** (`Ctrl+I`), **Underline** (`Ctrl+U`), **Strikethrough**, and **Highlight**.
   - **Bullet list** and **Numbered list** (press Enter on an empty item to leave the list).
   - **Checklist**: turns selected lines into `☐` items. Click a box to switch it between `☐` and `☑`; Enter on a checklist line continues with a new `☐` item, and Enter on an empty item exits the checklist.
4. Changes autosave about 0.7 seconds after you stop typing, and immediately when you switch notes, search, go back, or close the app. `Ctrl+S` saves right away.
5. **Search notes…** filters by title and body text. **Delete** asks for confirmation first and cannot be undone.

Everything is stored in one local SQLite file at `%LOCALAPPDATA%\ProjectHub\notes.db`. There are no accounts, cloud sync, or network calls; to back up or move your notes, copy that single file while the app is closed.

### Safety rules

- Rich formatting is stored as HTML in the `notes` table alongside plain text for search and snippets; only one local database file is used.
- Every SQL statement uses bound parameters, and search wildcards (`%`, `_`) are escaped so they match literal characters.
- If the database cannot be opened, the Notes page explains the problem and offers **Try again** instead of failing silently. If a save fails, edits stay on screen and an error banner appears so nothing is lost.

## File Converter

1. Open **File Converter** from the home menu and click **Browse files…** (`Ctrl+O`). The same in-app file browser opens: use **Up**, **This PC**, and the Home/Documents/Desktop/Downloads shortcuts, double-click a folder or press Enter to open it. Type in **Search this folder and subfolders…** to search the whole subfolder tree by name, folder path, kind, size, modified date, or extension (every word must match, nested matches show their relative path, matching text is highlighted, and `N of M shown` reports the filter; the tree is scanned in the background with a **Searching subfolders…** loading state so typing stays responsive, and the search clears when you open another folder). Double-click a file to open it in its Windows app, or select it and click **Choose "<file>"** (or press Enter) to use it here. Cancel or `Esc` returns without choosing anything.
2. Check the source card, pick an output format under **Convert to**, and click **Convert**. Conversion runs in the background; the status line reports the saved file and its path when it finishes. Double-click the saved path to open the converted file in its app.
3. **Choose another file** opens the browser again (starting at the current file's folder); **Convert again** makes another copy instead of overwriting.

Supported conversions:

- **Spreadsheets** — CSV → Excel workbook (`.xlsx`) and `.xlsx` → CSV.
- **Documents** — Word (`.docx`) → PDF or plain text (`.txt`); PDF → Word (`.docx`, or a text-only Word file) or plain text; text (`.txt`) → PDF or Word.
- **Images** — PNG, JPG/JPEG, BMP, WebP, GIF, and TIFF → PNG, JPG, BMP, or WebP (any format other than the one it already is, e.g. PNG → JPG/WebP/BMP, JPG → PNG/WebP/BMP). Transparent images flattened to JPG get a white background.

### Limits and safety rules

- Everything runs on this PC with no uploads; the original file is never modified. The same in-app file browser search works for choosing files in File Converter, Archive Manager, and BIT's **Open a file…**.
- Output is saved next to the original file. Existing files are never overwritten: name clashes become `name (converted).ext`, `name (converted 2).ext`, and so on.
- If a conversion fails, no partial output file is left behind and the reason is shown inline.
- PDF text extraction uses `pypdf`. Blank or scanned PDFs have no selectable text and are refused with a message: OCR is not available offline in this app. Password-protected PDFs must have their password removed first.
- **Layout is kept by Microsoft Word, when it is installed.** Word → PDF, PDF → Word, and text → PDF are done by the Word on this PC (hidden, source opened read-only, macros disabled), so fonts, images, tables, headers, and page breaks survive. It takes a few seconds per file. PDF → Word is Word's own reconstruction, so check complex pages. An unactivated or reduced-functionality Office can block PDF → Word; pick **Word document (.docx), text only** then.
- Without Word those conversions are labelled **text only** (or **basic characters only**): a plain Helvetica PDF where characters outside Windows-1252 become `?`, and Word files with paragraphs only.
- CSV ↔ Excel covers cell values in the first worksheet (no styling, formulas, or macros). Excel dates are written as `YYYY-MM-DD`. Excel itself is not used.
- Only the modern Office formats above are supported; legacy `.doc`/`.xls`/`.ppt` are not converted.
- Image conversion uses Qt's built-in codecs; damaged or unsupported images report an error instead of writing a broken file.

## Archive Manager

1. Open **Archive Manager** from the home menu.
2. **New archive…** builds a ZIP. Click **Add files or folders…** to browse this PC with the in-app browser: select any number of files or folders and click **Add items** (double-click opens a file or folder in its app instead). Folders are zipped with everything inside them, including empty subfolders. Use **Remove selected** or **Clear** to adjust the list, double-click an item in the list to open it in its app, type a name (`.zip` is added automatically), and click **Create ZIP**. The new archive opens in the archive view.
3. **Open archive…** shows only ZIP and TAR archives in the browser. Choose one to see its contents: name, type, size, packed size, and modified date.
4. **Extract all** or select rows and click **Extract selected**. Extraction always creates a new folder next to the archive, named after it (e.g. `photos.zip` → `photos\`), and reports the folder path. Double-click the archive path to open the archive in its app; double-click a file inside the archive to open a temporary copy in its app; double-click the extracted folder path to open the folder in File Explorer. Double-click a file in the browser instead of choosing it to open it directly.
5. For ZIP archives, **Add files…** appends more files or folders, and **Delete selected** removes entries (folders are removed with everything inside them) after a confirmation. **Open another…** switches archives; **Close archive** returns to the start.

### Supported formats and safety rules

- Everything runs on this PC using Python's built-in `zipfile` and `tarfile` modules. No external archive tools are called.
- **ZIP** — create, browse, extract, add, and delete. **TAR / TAR.GZ / TGZ / TAR.BZ2 / TAR.XZ** — browse and extract only.
- **RAR and 7z are not supported**: they need external libraries or tools, and this app stays self-contained. Password-protected or encrypted archives are not supported and are refused with a message.
- Existing files are never overwritten. New archive names and extraction folders get ` (2)`, ` (3)`, and so on; name clashes inside an extraction folder become `name (2).ext`; duplicate names added to a ZIP are renamed inside the archive. Archive creation never touches the source files.
- Archive paths are validated before extraction starts: absolute paths, drive letters, `..` segments, and other unsafe member names are rejected so nothing can be written outside the extraction folder. Symlinks and special entries found in TAR archives are skipped and counted; symlinks inside folders being zipped are skipped.
- Adding to or deleting from a ZIP rewrites it through a temporary file in the same folder and replaces the original only when the rewrite succeeds. Deleting cannot be undone. Invalid characters in a typed archive name are replaced, and archive creation refuses empty selections.

## PDF Tools

Drop PDFs on the page or add them with the in-app browser, pick an action, and click **Create PDF**. Originals are never changed; results are new files next to them, and existing files are never overwritten.

- **Merge** — joins the listed files top to bottom (**Move up** / **Move down** sets the order).
- **Split** — one PDF per page, in a new `name - split` folder.
- **Keep or reorder pages** — type pages in the order you want, e.g. `3, 1, 5-7`.
- **Rotate** — 90° either way or 180°, for the listed pages or all of them.

Password-protected PDFs are refused.

## Image Tools

Batch-makes copies (`name - clean.jpg`) of PNG, JPG, BMP, WebP, and TIFF pictures: optionally smaller (longest side, never upscaled), in another format (JPG, PNG, WebP), and at a chosen quality. The camera's rotation is applied, then all EXIF and text metadata (location, camera, dates) is left out. Animated images are refused.

## Bulk Renamer

Choose a folder, type a pattern (`{name}`, `{date}`, `{n}` / `{nn}` / `{nnn}`), and optionally find-and-replace or change letter case. The table previews every new name; **Rename** stays off while any name clashes or is invalid. File extensions are kept, system and key files are not listed, and **Undo last rename** restores the newest batch (its journal is in `%LOCALAPPDATA%\ProjectHub\rename-undo`).

## Duplicate Finder

Choose or drop a folder; files with identical content (SHA-256) are grouped, most wasted space first. Tick files yourself or use **Tick all extra copies**, then **Delete ticked…**. Deleting is **permanent** and uses the Storage Cleaner's confirmation and protection rules. **Tick all extra copies** leaves sets you ticked by hand alone, and the confirmation names the copy each set keeps. Right before deleting, the files are read again: a file is only removed if an identical copy stays. Empty files, links, system and key files, and online-only cloud files are skipped.

## Password Generator

Random passwords (12–48 characters, chosen character kinds, optional no look-alikes) or pronounceable passphrases (4–8 made-up words), from Python's `secrets`. Nothing is saved. **Copy** asks Windows clipboard history to skip the text and clears the clipboard after one minute or when the app closes.

## Storage Cleaner

Finds what is taking space and removes it **permanently** (no Recycle Bin, no undo), after a strong confirmation. Two tabs:

- **Installed apps** — every desktop app Windows lists as uninstallable, with its size and install date. Sizes come from Windows' own estimate; when there is none, the install folder is measured (marked `~`). The install date is Windows' recorded date, or when the app's entry was last written. Click any column title to sort (default: biggest first); type in the filter box to search by name or publisher.
- **Files & folders** — pick a location (Downloads, Documents, Desktop, Pictures, Videos, Music, Temporary files, or a whole drive). It lists the items in that folder with folders sized recursively, biggest first; double-click a folder to open it, double-click a file to open it in its Windows app, **Up** to go back, and switch to **Biggest files inside, all levels** to see the largest files at any depth (top 300). Every column can be sorted.

In **Files & folders**, everything you tick is also kept in a **Selected for deletion** list under the table (with a running count and total size). It stays while you open folders, go Up, switch between "items" and "biggest files", or rescan, so you can gather items from many places and delete them in one go. Double-click an entry in that list to open it in its app. Select entries in that list and press **Remove from list** to take them off (the files are untouched), or **Clear all**. Items that get deleted leave the list; if you cancel the confirmation the list is kept.

Tick any number of rows and press the red button. BIT-style one-click is deliberately not possible: first it counts exactly what would go (files, bytes, leftover folders), then a window lists every item, shows warnings (OneDrive copies are removed too, keys or logins found inside, items skipped), and the red button stays disabled until you tick "I understand this is permanent". **Cancel** is the default button.

- **Deleting files** is a real delete: read-only files are cleared and removed, junctions and links are removed but never followed (what they point to is untouched), locked items are skipped and reported at the end.
- **Uninstalling** runs each app's own uninstaller (Windows shows its permission prompt when needed; MSI apps are removed silently) and waits for it. Only if it succeeded does the Cleaner delete that app's leftovers, and only folders whose name matches the app exactly in the usual places: `%LOCALAPPDATA%`, `%LOCALAPPDATA%\Programs`, `%APPDATA%`, `%ProgramData%`, `Program Files`, `Publisher\App` below those, and the app's own install folder when its name matches the app. The leftover folders are listed in the confirmation before anything runs. If an uninstall fails, nothing of that app is deleted.
- **Never listed and never deletable**: Windows, Program Files and ProgramData as a whole (apps are removed through their uninstaller), the system and personal root folders themselves (user profile, Documents, Downloads, Desktop, AppData, the Temp folder itself, drive roots), `AppData\*\Microsoft`, this app's own files, system files (`pagefile.sys`, hidden system items), anything holding keys or credentials (`.ssh`, `.gnupg`, `.aws`, `*.pem`, `*.key`, `*.kdbx`, `.env`, browser `Login Data` and `Cookies`, password stores), and links. Apps that are Windows components, updates, redistributables and runtimes (Visual C++, .NET, WebView2, Edge), drivers (graphics, chipset, audio, Bluetooth), security tools, virtualization, and SQL Server are not listed. The protection is checked again right before every delete, so a hand-edited selection can't get around it.
- Limits: Microsoft Store (UWP) apps aren't listed; apps with no uninstaller are skipped; an uninstaller that shows its own window still needs you to click through it; leftover registry entries are left alone (only files and folders are removed); sizes are file sizes, not disk clusters. The window freezes nothing, but a very large folder can take a while to measure; **Stop** cancels.

## Machine Optimizer

One button, **Optimize my machine**, runs routine maintenance that is safe to repeat. Untick anything you don't want; **Stop** ends the run after the current step. The list shows how much each cache cleanup could free before you start.

- **Cache cleanup** (files only, never settings): your `%TEMP%` and `C:\Windows\Temp` (files older than a day), `C:\Windows\Prefetch` (`*.pf`), Edge/Chrome/Firefox caches (not cookies, passwords, history, or bookmarks), thumbnail and icon caches, and crash dumps / Windows Error Reporting files. Links are never followed, files in use are skipped, and each cleanup is limited to a short fixed list of folders, so it can't wander into your documents.
- **Windows tools**, run by their full System32 path: flush DNS, `DISM /RestoreHealth /LimitAccess` (local sources only, no download), `sfc /scannow`, `DISM /StartComponentCleanup`, `chkdsk /scan` (online, read-only; it never schedules a repair or locks the drive), and `defrag /O` per fixed drive (TRIM on SSDs, defrag on hard disks).
- **Administrator rights**: the Windows tools and the Windows-folder cleanups need them. The app asks once through Windows' own permission prompt and runs all of them together in a second hidden copy of itself, which only accepts task ids from a fixed list. Decline the prompt and the rest still runs; those steps show "Skipped".
- Limits: DISM, SFC, and the disk scan can each take many minutes. Results are reported as Windows reports them; "Problem" means the tool said so, nothing was forced. This does not change settings, services, startup items, or the registry, and it does not guarantee a faster PC; it removes junk and repairs damage.

## Hardware Monitor

A live view of what this PC is doing right now. Everything is measured locally with Windows' own readings, and refreshes every second while the page is open (the timer stops when you go back):

- **CPU and memory gauges** — system-wide CPU load and physical RAM use as round gauges; the ring turns red from 90%.
- **Activity chart** — the last 60 seconds of CPU and memory as two lines.
- **This PC** — device name, Windows version, processor name, logical cores, commit charge, uptime, and process count.
- **Drives** — used and free space for each fixed drive as a bar (green, amber from 75%, red from 90%).
- **Top processes by memory** — the seven programs using the most RAM, grouped by program name.

Limits: CPU load is system-wide (not per-core); temperatures and GPU load are not available through Windows without vendor drivers or extra tools, so they are not shown; process memory is each program's working set.

## Local AI Assistant BIT (prototype)

> **Prototype.** BIT is in an early stage: some features are not available yet and it can only do a few tools. It is marked PROTOTYPE on the home list, in its title bar, and in a notice inside the page. Anything it doesn't understand is skipped, never guessed.

A local assistant for this PC. Basic text commands need no model, account, or download: a small rule-based parser turns typed commands into Windows actions. Two optional add-ons run locally after a one-time approved download: **voice input** (whisper.cpp) and a **local brain** (llama.cpp with a Qwen3 model) for natural requests and short chat.

1. Open **BIT** from the home menu and type a command, then press Enter or click **Run**.
2. Commands:
   - **Open apps** — `open notepad`, `open calculator`, `open chrome`, `open settings`, and a few more built-in names.
   - **Open files and folders** — `open C:\path\to\file.pdf`, or click **Open a file…** (`Ctrl+O`) to pick one in the in-app browser.
   - **Windows** — `list windows`, `switch to Notepad`, `close Notepad`. Window names match exactly first, then partially; ambiguous names list the matches.
   - **Screen and PC** — `screenshot` saves a PNG to `Pictures\ProjectHub`, `lock pc` locks Windows.
   - **Installed apps** — `list apps` (or `list apps adobe` to filter) reads the Start Menu shortcuts; `open <name>` launches any listed app by exact or unique partial name. Microsoft Store apps (Sticky Notes, Calculator…) are included: the list comes from Windows' own `Get-StartApps` (a built-in PowerShell cmdlet run locally, about 1.5 s the first time, cached until BIT restarts). If a name isn't found, BIT says it doesn't look installed.
   - **Find folders and files** — `find my monorepos folder` (also `locate`, `where is`) searches your drives by name, breadth-first, a few levels deep, for up to ~4 s, skipping Windows, Program Files, AppData and `node_modules`; it tolerates small typos. `open monorepos folder` falls back to the same search when the name isn't an app, and opens the match if there is exactly one best hit. Executables and scripts found this way are never opened by name; give the full path. Read-only, local, stdlib only.
   - **Folder inside folder + PowerShell** — `open the ukayapp folder inside the monorepos folder` resolves the outer folder, then looks for the inner one under it. `start powershell in <folder>` (or `... under that path` / `there`, meaning the last folder BIT opened) starts a new PowerShell window in that folder, titled "BIT PowerShell - <folder>". `type <command> there` or `start opencode there by typing headroom wrap opencode -- --auto` types the command into that window and presses Enter. This works **only** in a PowerShell BIT opened, shows the exact text in a confirmation every time, accepts one line only (no newlines, 500 characters max), and refuses destructive words (`rm`, `Remove-*`, `del`, `format`, `shutdown`, `taskkill`, `git clean`, `--force`…). The word list is a safety net, not a sandbox: read the confirmation. Typing into any other shell is still refused. The local brain cannot reach these commands; the typed parser handles them. Polite openers ("can you", "please") are ignored.
   - **Any open terminal, launchers** — `type <command> there` also works in a PowerShell or terminal you opened yourself (found by window class: console windows and Windows Terminal), but only when exactly one such window is open (a PowerShell BIT started always wins); with several it lists them and types nothing. Same rules as above: confirmation with the exact text, one line, destructive words refused, and nothing is typed unless that window actually came to the front. `start claude code` / `start opencode` type `claude` / `opencode` into it. Add or change launchers in `%LOCALAPPDATA%\ProjectHub\jexter\launchers.json`, for example `{"opencode": "headroom wrap opencode -- --auto"}`. Spoken "cloud code" is corrected to "Claude Code".
   - **Reopening apps** — `open previously opened apps` (also `reopen my last apps`) reopens up to the last 8 apps BIT opened, remembered in `opened_apps.json` in BIT's data folder (apps only, not files, folders or websites).
   - **Learning your PC** — every time Project Hub starts, a background thread reads your installed apps (Start menu and Store, via `Get-StartApps`) and folder names, and saves them to `%LOCALAPPDATA%\ProjectHub\jexter\machine_profile.json` (plain JSON you can open). Opening an app now ignores punctuation and spacing (`GitHub.Desktop`, `navi cat`) and accepts a clearly closest sound-alike (`navigot` → Navicat Premium 17, `larragon` → Laragon); if two apps are equally close it asks instead of guessing, and file names like `setup.exe` are never guessed. A name that is an installed app opens without the "can run code" warning; unknown `.exe`/script names and files still warn. Commands: `learn my pc` (rescan now, a few seconds), `what do you know` (counts and examples), and `remember that navigot means navicat` (or `when I say hooker app I mean ukayapp`), which saves to `aliases.json` and is applied to spoken text before parsing. Voice also gets your app and folder names in whisper's prompt. The brain cannot reach these commands. Limit: apps installed after startup are picked up on the next start or `learn my pc`.
   - **Follow-ups (conversation memory)** — BIT remembers the current conversation, in memory only. After an `open` that failed or was only a closest guess, you can correct it: `it's a website` (also `website`, `search it`, `open it in the browser`) searches the web for that name in your default browser (BIT itself makes no network call; Windows hands the search address to the browser), `it's a folder` looks for a folder, `no` (or `wrong`) makes BIT ask what you meant and then takes your next short answer as the name (`it's navicat`, or just `navicat`), and `I meant navicat` works at any time. A follow-up only refers to the one thing just attempted: an unrelated message drops it. A guessed app now says `It was my closest match to "…"`. You can also say `search the web for …`, `look up …`, or `open <name> website` directly. The local brain is given the last six turns so it can follow up too (it can use the same web search, nothing else new). **Clear conversation** empties the log, the follow-up context and the brain's history.
   - **Skipping what it can't do** — in a multi-step line, a step that BIT doesn't understand, that fails, or that you decline is skipped and the rest still run, followed by `Finished: N of M steps done, K skipped`. Steps that need an earlier step (`start powershell there`, anything typed into the shell) are skipped when that earlier open/shell step failed, so nothing is typed into the wrong place. A destructive step still blocks the whole line before anything runs. A step that reads like a sentence ("tell me a joke") is skipped instead of being treated as an app name.
   - **Several steps** — `open edge then open facebook` or `open file explorer, edge and word` runs the steps in order (a step without a verb reuses "open"). A failed or declined step is skipped and the rest still run (see "Skipping what it can't do"), and any destructive step blocks the whole plan before anything runs. The local brain can also return several `CMD:` lines (max 5); a plan with any invalid step is dropped.
   - **Websites** — `open gmail.com`, `go to github.com`, `open gmail`, `open youtube` hand the address to your default browser through Windows; BIT itself makes no network call.
   - **Browser** (Chrome, Edge, Firefox, Brave, Opera, Vivaldi; uses the topmost open browser window) — `new tab`, `close tab`, `reopen tab` (Ctrl+Shift+T), `next tab`, `previous tab`, `tab 3`, `refresh`, `hard refresh` (Ctrl+Shift+R), `back`, `forward`, `new window`, `incognito`, `history`, `downloads`, `zoom in/out`, `find`, `search <words>` (types into the address bar).
   - **Removed on purpose** — mouse movement/clicks/scrolling, arbitrary key presses (`press/trigger keys`), and typing text into named windows are no longer available; BIT keeps browser shortcuts, PowerShell typing, and launchers listed above.
   - **Help** — `help` prints the command list.
3. Once voice is set up, **hold Space** anywhere on BIT to talk and release to send (from setup it switches to the command screen while recording). Typed commands and voice share the same command bar; spoken text appears as **You (voice)** in the log.
4. With the optional local brain installed, natural requests like "open the calculator for me" or "please lock my computer now", short chat like "thank you" or "what can you do?", and greetings with requests like "good day bit, can you open my edge browser and search for facebook" work too — BIT replies and then runs the actions.
5. **BIT setup…** (renamed **BIT settings…** once voice or the brain is ready) opens the optional voice and local brain setup card. **Clear conversation** empties the log; the log is not saved between sessions.

### Safety rules

- Only BIT's fixed command set runs: help, list windows/apps, switch/focus, close window, open app/file, screenshot, lock PC, browser shortcuts, PowerShell typing/launchers, learn/teach, find, and web search (`core/jexter_control.py`, stdlib `ctypes` + `SendInput`).
- **Destructive actions are refused**: lines starting with delete, remove, erase, purge, wipe, format, uninstall, kill, shutdown, restart, sign out, empty, clear, and similar, plus "recycle bin" and "clear browsing data". Delete/Alt+F4/Win+R/Win+X combinations and shell typing are refused or gated as described above; shell typing has its own destructive-word denylist and confirmation.
- Browser shortcuts and shell typing go to the focused browser or chosen terminal window; Windows ignores injected input to apps running as administrator. Anything unrecognized gets a short "I don't know that command yet" reply (or asks the local brain when it is installed).
- The local brain can only suggest those same commands. Its answer is parsed back through BIT's parser; `CMD:` actions must be an allowed kind, have a known app alias or existing path for `open`, and match the user's words plausibly. The brain never runs shell commands, scripts, or arbitrary text. It may return one `SAY:` line and up to five `CMD:` lines; the reply is shown as plain text and any invalid plan is dropped while the reply is kept.
- **Close window**, **lock pc**, and opening executable file types (`.exe`, `.bat`, `.cmd`, `.ps1`, `.msi`, `.lnk`, and similar) ask for confirmation first, even when the brain suggested them. Locking and closing can lose unsaved work.
- Apps and files open through the normal Windows shell, so they behave exactly as if you double-clicked them. BIT does not elevate privileges.
- Screenshots capture the primary screen and never overwrite an existing file: repeats in the same second become `Screenshot … (2).png`, `(3)`, and so on.
- No network, model files, or downloaded runtimes are needed for the basic text commands.

### Optional voice (Phase 2)

Voice is off until you set it up in **BIT setup…**. Nothing is downloaded until you approve the consent prompt; nothing is sent anywhere.

1. The setup card's **VOICE INPUT** section shows the speech engine status, the default microphone preflight (`Microphone ready: <name>` or the exact reason it can't open), and **Test microphone**.
2. **Test microphone** records about 2.5 seconds and updates live as it hears you: "Hearing you · input 55%" while sound arrives, then "Microphone works", or "didn't hear any sound — check that it isn't muted", or the Windows error if the mic can't start. It uses Windows shared mode, so other apps such as Discord can use the same microphone at the same time; only an app holding it in exclusive mode blocks it, and that error is shown.
3. Pick a speech model from the list:
   - **Tiny (English)** — 74.1 MB — Fastest · least accurate
   - **Base (English)** — 141 MB — Recommended balance
   - **Small (English)** — 465 MB — Slowest · most accurate
4. Click **Download**. The first download shows a consent prompt with the exact total size in bytes, the storage folder (`%LOCALAPPDATA%\ProjectHub\jexter`), free space, and the one-time internet note; if space is short (50 MB headroom), it refuses with the numbers instead of starting. Once approved, that consent is remembered and later voice/brain downloads start without asking again.
5. BIT downloads the speech engine (whisper.cpp Windows CPU build, 8.7 MB, extracted flat to `runtime\`) if needed, then the model (to `models\`), checks both against pinned SHA-256 hashes, and reports progress on the shared progress bar. **Cancel** discards partial files. Downloads never auto-update or check for newer versions.
6. Hold **Space** anywhere on BIT — the command screen or setup card — while you speak, then release; from setup it switches to the command screen while recording. Space is ignored while you type in a non-empty command box, while a mic test is running, while the file browser or a dialog is open, or while BIT is busy transcribing/thinking/downloading, and with modifiers; releasing cancels cleanly if the app loses focus. While holding, a live input level bar and status line show "Listening · input 40% — release Space to send" or "no sound yet — check your mic."
7. Voice tries built-in deterministic commands first; if the local brain is installed, other phrases (including "Hey BIT, open the calculator for me") and greetings go to the brain. Spoken wake phrases ("Hey BIT", "Good morning/day/afternoon/evening BIT", "BIT", "Hi BIT", …), trailing punctuation, and common mishearings such as "Bitt" are stripped before commands run.
8. Radio buttons pick the active model per category when several are downloaded (voice and brain selections are separate). **Remove** deletes a model file and asks first.

Voice details and pins:

- Speech engine: whisper.cpp nightly tag **`b5907`** (stable tags publish no Windows binaries), `whisper-bin-x64.zip`, **9,168,428 bytes** (8.7 MB), SHA-256 `ecca07b277d943e9b9f4712856a144b857271a6b333104e511e1988e80db582b`, from `https://github.com/ggml-org/whisper.cpp/releases/download/b5907/whisper-bin-x64.zip`. Only the minimal pinned files (`whisper-cli.exe`, `whisper.dll`, `ggml.dll`, `ggml-base.dll`, and the `ggml-cpu-*.dll` set) are extracted.
- Speech models are pinned to Hugging Face commit `5359861c739e955e79d9a303bcbc70fb988958b1` of `ggerganov/whisper.cpp`:
  - Tiny: `ggml-tiny.en.bin`, 77,704,715 bytes, SHA-256 `921e4cf8686fdd993dcd081a5da5b6c365bfde1162e72b08d75ac75289920b1f`, `https://huggingface.co/ggerganov/whisper.cpp/resolve/5359861c739e955e79d9a303bcbc70fb988958b1/ggml-tiny.en.bin`
  - Base: `ggml-base.en.bin`, 147,964,211 bytes, SHA-256 `a03779c86df3323075f5e796cb2ce5029f00ec8869eee3fdfb897afe36c6d002`, `https://huggingface.co/ggerganov/whisper.cpp/resolve/5359861c739e955e79d9a303bcbc70fb988958b1/ggml-base.en.bin`
  - Small: `ggml-small.en.bin`, 487,614,201 bytes, SHA-256 `c6138d6d58ecc8322097e0f987c32f1be8bb0a18532a3f88f734d1bbf9c41e5d`, `https://huggingface.co/ggerganov/whisper.cpp/resolve/5359861c739e955e79d9a303bcbc70fb988958b1/ggml-small.en.bin`
- Personal vocabulary (`core/jexter_vocab.py`, local, nothing stored): before each transcription BIT reads the folder names on your drives and home folder (three levels deep, about 1.5 s the first time, cached 10 minutes) plus installed app names. Distinctive recent folder names (like `UkayApp`) are appended to whisper's `--prompt` as "My folders: …", and afterwards any 1–3 word span that is spelled or sounds close to one of those names is corrected ("hooker app" → `UkayApp`, "monorepose" → `MonoRepos`). Words already spelled right and ordinary command words are left alone. Typed text is never corrected. Limit: a similar-sounding phrase can be over-corrected into a folder name ("keep app" → `UkayApp`); the log shows the corrected text.
- Wake-word accuracy: whisper is prompted (`--prompt`) with "BIT, open notepad, open calculator, open Chrome, open File Explorer, open Settings, list windows, switch to Notepad, close Notepad, take a screenshot, lock PC, help." so "Hey BIT" transcribes as text rather than being dropped. Tiny is fastest (~2 s for a short clip on a 4-core CPU) but least accurate; Small is most accurate but slower (~13 s on the same machine). Base is the middle ground.
- Recordings are 16 kHz mono WAV, capped at 30 seconds, stored in the temp folder only while transcribing, and deleted right after. Near-silent recordings are dropped before the engine runs, non-speech tokens are suppressed, and too-short holds are rejected with a message.
- `whisper-cli.exe` runs as a local child process (`CREATE_NO_WINDOW`) per recording and exits when done. Microphone access uses Windows `waveIn` APIs; no extra audio library is bundled.
- The voice model is separate from the brain model; nothing in voice uses a chat model. Nothing is sent anywhere. The downloader (`urllib` HTTPS) only contacts `github.com` and `huggingface.co` during approved downloads.

### Optional local brain (Phase 3)

The local brain is off until you download it in the **LOCAL BRAIN** section of **BIT setup…**:

1. The section shows the brain engine status (llama.cpp CPU completion runtime) and three Qwen3 GGUF models with sizes and notes. You can download any or all; **Remove** asks first, and a radio button picks the active brain model independently of the voice model.
2. Downloads use the same checksum-pinned, consent-once flow as voice: exact total bytes, folder, free space, and 50 MB headroom are checked before starting; progress and **Cancel** use the shared bar. The runtime is extracted to `runtime\brain\` (a separate folder so DLL names shared with whisper.cpp never collide); models go to `models\brain\`.
3. Once a brain engine and model are ready, unrecognized typed or spoken phrases are sent to the local brain in a background worker. The status line shows "Thinking with the local brain…"; navigating away, opening setup/browser, or closing cancels the process. If it fails, the error is shown in the log; if it has no usable answer, BIT says "I'm not sure how to do that yet. Type \"help\" to see what I can do."
4. Natural phrasings such as "open the calculator for me", "please lock my computer now", "what can you do?", and "thank you" work, and greetings with actions ("good day bit, can you open my edge browser and search for facebook") get a reply plus executed steps; missing-path errors like `open C:\nope\file.txt` stay deterministic and are not sent to the brain.

Brain pins:

- Brain runtime: llama.cpp nightly tag **`b13368`** (there is no stable Windows binary asset), `llama-b13368-bin-win-cpu-x64.zip`, **27,446,602 bytes** (26.2 MB), SHA-256 `6ddc1b22f4d41c191097cb1474e6ccc64d76f006c2b178cb04c61e64cddc103f`, from `https://github.com/ggml-org/llama.cpp/releases/download/b13368/llama-b13368-bin-win-cpu-x64.zip`. Extracted flat into `runtime\brain\`: `llama-completion.exe`, `llama-completion-impl.dll`, `llama.dll`, `llama-common.dll`, `ggml.dll`, `ggml-base.dll`, `libomp.dll`, and the listed `ggml-cpu-*.dll` CPU variants. Only these pinned members are extracted; the archive's server/bench/quantize tools are ignored.
- Brain models (pinned Hugging Face commit URLs; SHA-256 equals the repo LFS object id):
  - **Qwen3 0.6B** — `Qwen3-0.6B-Q8_0.gguf`, **639,446,688 bytes** (610 MB), SHA-256 `9465e63a22add5354d9bb4b99e90117043c7124007664907259bd16d043bb031`, `https://huggingface.co/Qwen/Qwen3-0.6B-GGUF/resolve/23749fefcc72300e3a2ad315e1317431b06b590a/Qwen3-0.6B-Q8_0.gguf` — Fastest · simple requests (~6–10 s per query on a 4-core CPU).
  - **Qwen3 1.7B** — `Qwen3-1.7B-Q8_0.gguf`, **1,834,426,016 bytes** (1.7 GB), SHA-256 `061b54daade076b5d3362dac252678d17da8c68f07560be70818cace6590cb1a`, `https://huggingface.co/Qwen/Qwen3-1.7B-GGUF/resolve/90862c4b9d2787eaed51d12237eafdfe7c5f6077/Qwen3-1.7B-Q8_0.gguf` — Recommended balance (~15–22 s per query on a 4-core CPU).
  - **Qwen3 4B** — `Qwen3-4B-Q4_K_M.gguf`, **2,497,280,256 bytes** (2.3 GB), SHA-256 `7485fe6f11af29433bc51cab58009521f205840f5b4ae3a32fa7f92e8534fdf5`, `https://huggingface.co/Qwen/Qwen3-4B-GGUF/resolve/bc640142c66e1fdd12af0bd68f40445458f3869b/Qwen3-4B-Q4_K_M.gguf` — Smartest · slowest on CPU; needs roughly 3 GB of free RAM.
- Brain behavior: a raw ChatML prompt with a few-shot instruction set ("CMD: …" for actions, "SAY: …" for one short sentence, or one `SAY:` line followed by up to five `CMD:` lines for a greeting plus actions), thinking disabled via an empty `thinking` prefill, and deterministic generation (`--temp 0`, `-n 96`, `-c 1024`, `--offline`, `-no-cnv`, `--no-warmup`, `--simple-io`, no window) through `llama-completion.exe`; timeout is 180 seconds and cancel stops the process. The app parses the output itself and rejects invalid, implausible, or non-whitelisted actions instead of trusting the model.
- Without the brain installed, unrecognized input still replies "I don't know that command yet. Type \"help\" to see what I can do. Open BIT setup to add the optional local brain for natural requests and chat." No model, network, or runtime is required for the basic commands.

### Isolated tests

BIT's offscreen UI tests patch `downloads.data_dir` to a temp folder and mock `check_microphone`, `Recorder`, `transcribe`, `interpret`, and `QThreadPool` so they never touch real `%LOCALAPPDATA%\ProjectHub\jexter` data, open the microphone, run a downloaded model, or use the network. Core tests use temp dirs and fake archives; the only real downloads are the ones you approve in the app.

## License and contributing

ToolKits is **source-available, not open source**. You may download the released `LocalKit.exe` and use it for
personal or internal use, and you may read the code. You may **not** copy, reuse, modify, redistribute, or sell
any part of it, or use it to train AI models, unless the owner gives you written permission. Only collaborators
the owner has added to this repository may reuse the code or contribute to it. Full terms: [LICENSE](LICENSE).

**Want to reuse the code, contribute, or become a collaborator?** Email **jextertomas@gmail.com** with the subject
`ToolKits license request`, and tell me who you are (name and GitHub username), what you want to do and in which
project, and whether it is personal, open-source, or commercial. Each request is decided individually, and nothing
counts as permission until it is given in writing.

## Adding a future project

1. Follow **Local-first ground rules** above: keep the project local and standalone, and report any external package, tool, executable, service, or process it needs (what, why, cost/risk) before adding it — never add one silently.
2. Add a `ProjectInfo` entry (with `group` and a one-line `summary`) in `src\project_hub\projects.py`; the sidebar and home page update automatically.
3. Create its page widget under `src\project_hub\ui\`.
4. Register the page in `MainWindow._create_page` in `src\project_hub\ui\main_window.py`.
5. Update the offline guardrails (`tests\test_offline.py`), `--self-check`/`--smoke-test`, tests, and this README.

## Look and motion

Flat design: cool off-white surfaces, deep-indigo text, the yellow brand colour for primary actions, and indigo as the complementary accent (focus rings, selection, hover tints). Motion lives in `ui/motion.py`:

- **Pages** fade and rise when you switch tools; in-page panels slide (`AnimatedStack`).
- **Buttons** (`AnimatedButton`) grow slightly on hover and shrink on press. Action buttons (Convert, Create ZIP, Extract, Organize, Optimize, Update now, Refresh) turn their text into a spinner while the work runs, then a drawn check (or a cross on failure), then the text returns. Clicks are ignored while a button is loading.
- Motion is skipped when Windows' "Show animations" setting is off or `LOCALKIT_NO_ANIMATION` is set. Tests run with it off and turn it on explicitly in `tests/test_motion.py`.

## Optional app update

The home page has a **Check for updates when online** checkbox (on by default, saved in `%LOCALAPPDATA%\ProjectHub\update.json`). When on, ToolKits makes one request to the GitHub releases API for this project at startup. Offline, or on any error, nothing happens and nothing is shown. If the latest release is a newer `MAJOR.MINOR.PATCH` than the running one, a banner offers **Update now** or **Later**.

- Only a non-draft, non-pre-release build whose `LocalKit.exe` asset lives under this repository's release downloads **and** carries a SHA-256 is offered (GitHub's asset digest, or a `LocalKit.exe.sha256` asset). Size and checksum are verified; a mismatch is discarded.
- **Update now** downloads `LocalKit.new.exe` beside the running exe, renames the running exe to `LocalKit.old.exe`, moves the new file into place (rolled back if that fails), then restarts. The leftover `.old` file is deleted on the next start. If the exe sits in a folder you can't write to, the swap fails safely and nothing changes.
- Nothing is sent but the request itself (GitHub sees your IP and a generic `LocalKit-Updater/1` user agent). Limit: the checksum comes from the same release, so it catches corrupt downloads, not a compromised GitHub account. The exe is not code-signed.
- Running from source shows the banner without the **Update now** button.

## Offline guarantee

- Runtime dependencies are only PySide6 (QtCore/QtGui/QtWidgets) and pypdf; Notes uses Python's built-in `sqlite3` module, Archive Manager uses the built-in `zipfile` and `tarfile` modules, Hardware Monitor uses stdlib `ctypes` (Windows APIs), `shutil`, and `winreg` (read-only), and BIT uses stdlib `ctypes` (Windows APIs), `wave`, `subprocess`, `threading`, `tempfile`, and `urllib` (only in `core/jexter_downloads.py` and `core/updater.py`).
- `tests/test_offline.py` AST-scans the runtime package and fails if any networking module is imported or any URL literal appears outside `core/jexter_downloads.py` and `core/updater.py`; it also checks that those two are the only modules importing `urllib` and that every URL they embed uses HTTPS. Any Qt module beyond Core/Gui/Widgets is rejected.
- The PyInstaller spec (`LocalKit.spec`) excludes unused networking clients and all unused Qt modules. The stdlib HTTPS pieces (`socket`, `ssl`, `http`, `urllib.request`) are kept only for BIT's approved downloads; `ftplib`, `smtplib`, `poplib`, `imaplib`, `telnetlib`, `xmlrpc`, `webbrowser`, `asyncio`, `socketserver`, `selectors`, and `wsgiref` stay excluded. It trims PySide6's binary collection down to QtCore/QtGui/QtWidgets plus the Windows platform, native style, and image format plugins (ICO, JPEG, WebP, TIFF, GIF). QtNetwork, QtWebEngine, QML/Quick, QtPdf, and `opengl32sw.dll` are not shipped in the executable. Downloaded speech and brain runtimes/models are never bundled in the exe; they live under `%LOCALAPPDATA%\ProjectHub\jexter` only after an approved download.

## Development

Requires Python 3.11+ (developed on Python 3.15.1, Windows).

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pip install -e . --no-deps --no-build-isolation

# tests (extractors, Cleaner protection/delete/uninstall order and its offscreen UI, content classifier, planner, apply/undo, notes store, converter, archives, hardware snapshot, search matching/highlighting, BIT commands, downloads/install state for voice + brain, voice helpers/mic checks, local brain prompt/validation/process, file browser, file icons, offline guardrails, offscreen UI flows for commands, Space push-to-talk, setup, mic test, and brain fallback)
.\.venv\Scripts\python.exe -m unittest discover -s tests -t .

# optional hidden CLI checks
.\.venv\Scripts\python.exe -m project_hub --version
.\.venv\Scripts\python.exe -m project_hub --self-check
```

### Build the executable

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build.ps1
```

The script runs the tests, builds `dist\LocalKit.exe` with PyInstaller (`--onefile --windowed`, icon and assets embedded), then runs the packaged `--self-check` and `--smoke-test` before finishing. Pass `-SkipTests` to skip the source test run.

Icons are generated assets; `scripts\make_icon.py` regenerates them if needed (dev-only dependency: Pillow).

## Layout

```
run.py                       entry script used by dev runs and PyInstaller
LocalKit.spec              PyInstaller one-file build, module excludes, and Qt trimming
scripts/build.ps1            test + PyInstaller build + packaged verification
scripts/make_icon.py         regenerates assets (dev only)
src/project_hub/
  __main__.py                CLI flags (--version, --self-check, --smoke-test)
  app.py                     QApplication bootstrap
  projects.py                project registry shown on the home menu
  selfcheck.py               headless verification embedded in the exe
  core/                      models, file kinds, extractors, content classifier, planner, apply/undo operations, notes SQLite store, file converter engine, archive engine, hardware monitor readings (ctypes), local search matcher, BIT command parser and Windows actions, pinned downloader (voice + brain), voice recorder/transcriber with mic preflight, local brain prompt/validation/runner
  ui/                        theme, shared widgets, home page, organizer page (with search), inline folder/file browsers (file browser with search), search highlight delegate, file icons, converter page, archive page, notes page, hardware monitor page (gauges, activity chart, drives, processes), BIT page (commands, unified setup, mic test, Space push-to-talk, brain fallback), main window
tests/                       unittest suite (core, notes store, converter, archives, BIT commands/downloads/voice/brain, search matcher, file browser, file icons, offline guardrails, offscreen UI flows)
```
