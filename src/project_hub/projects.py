"""Registry of projects shown on the home menu.

To add a project later: add a ProjectInfo here, add its widget in ui/main_window.py,
and register it in MainWindow._create_page.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ProjectInfo:
    id: str
    name: str
    description: str
    features: tuple[str, ...]
    status: str = ""  # e.g. "Prototype": shown as a badge on the home list
    icon: str = ""  # asset file name; defaults to "<id>.png"
    group: str = ""  # home page heading; keep a group's projects next to each other
    summary: str = ""  # one line under the name, on the home page and page header
    nav: str = ""  # shorter sidebar name, if the full one is too long


PROJECTS: tuple[ProjectInfo, ...] = (
    ProjectInfo(
        id="files-organizer",
        summary="Sort a folder into groups, with preview and undo",
        name="Files Organizer",
        description=(
            "Sort any folder’s files by content and meaning, file type, extension, name, "
            "date, or size. Preview every move first, and undo the last batch anytime."
        ),
        features=("Content-aware grouping", "Preview before moving", "Undo last batch"),
        group="Files",
    ),
    ProjectInfo(
        id="renamer",
        summary="Rename many files by a pattern, with undo",
        name="Bulk Renamer",
        description=(
            "Rename every file in a folder by a pattern with numbers, dates, and find and replace. "
            "See the new names first, and undo the last batch."
        ),
        features=("Live preview", "Numbering & dates", "Undo last batch"),
        group="Files",
    ),
    ProjectInfo(
        id="duplicates",
        summary="Find identical files and delete the extras",
        name="Duplicate Finder",
        description=(
            "Find files with identical content in a folder and delete the extra copies. One copy "
            "of each always stays."
        ),
        features=("Content comparison", "Keeps one copy", "Permanent, confirmed delete"),
        group="Files",
    ),
    ProjectInfo(
        id="archive-manager",
        summary="Make, open, and edit ZIP and TAR archives",
        name="Archive Manager",
        description=(
            "Zip files and folders into new archives, look inside ZIP and TAR archives, "
            "extract everything or just what you select, and add or remove items in ZIPs."
        ),
        features=("Create ZIP archives", "Browse & extract", "Edit ZIP contents"),
        group="Files",
    ),
    ProjectInfo(
        id="notes",
        summary="Rich-text notes and checklists, saved on this PC",
        name="Rich Notes",
        description=(
            "A rich-text notebook for notes, to-dos, and checklists, with headings, lists, "
            "highlighting, and formatting. Every note is saved in a local database on this PC."
        ),
        features=("Rich text & checklists", "Autosave as you type", "Local SQLite storage"),
        group="Documents and media",
    ),
    ProjectInfo(
        id="file-converter",
        summary="Word, PDF, Excel, CSV, and image formats",
        name="File Converter",
        description=(
            "Convert spreadsheets, documents, and images between common formats on this PC: "
            "CSV to Excel, Word to PDF, PDF to Word, PNG to JPG, and more."
        ),
        features=("CSV ↔ Excel", "Word ↔ PDF", "PNG, JPG, BMP, WebP"),
        group="Documents and media",
    ),
    ProjectInfo(
        id="pdf-tools",
        summary="Merge, split, reorder, and rotate pages",
        name="PDF Tools",
        description=(
            "Merge PDFs, split them into single pages, keep or reorder chosen pages, and rotate "
            "pages. Originals are never changed."
        ),
        features=("Merge & split", "Reorder pages", "Rotate"),
        group="Documents and media",
    ),
    ProjectInfo(
        id="images",
        summary="Resize, compress, and strip photo details",
        name="Image Tools",
        description=(
            "Resize, compress, and convert many pictures at once. The copies carry no location, "
            "camera, or date details."
        ),
        features=("Batch resize", "Compress & convert", "Strips photo metadata"),
        group="Documents and media",
    ),
    ProjectInfo(
        id="cleaner",
        summary="Uninstall apps and delete large files",
        name="Storage Cleaner",
        description=(
            "See every installed app with its size and install date, and every file and folder "
            "sorted by size. Tick what you don't need, confirm, and it is uninstalled or deleted "
            "for good, leftovers included. System and sensitive items are never listed."
        ),
        features=("Apps by size & date", "Biggest files first", "Permanent, confirmed delete"),
        group="This PC",
    ),
    ProjectInfo(
        id="optimizer",
        summary="Clear caches and repair Windows in one run",
        name="Machine Optimizer",
        description=(
            "One click for routine PC maintenance: clears Temp, Prefetch, browser and crash caches, "
            "flushes DNS, repairs the Windows image and system files, checks the disk, and optimizes "
            "drives. Only caches are deleted; every step is safe to repeat."
        ),
        features=("One-click tune-up", "Cache cleanup", "DISM, SFC & disk check"),
        group="This PC",
    ),
    ProjectInfo(
        id="monitor",
        summary="Live CPU, memory, drives, and processes",
        name="Hardware Monitor",
        description=(
            "See what this PC is doing right now: live CPU and memory gauges, a 60-second activity "
            "chart, free space on every drive, system details, and the programs using the most memory."
        ),
        features=("Live CPU & RAM gauges", "Activity chart", "Drives & top processes"),
        group="This PC",
    ),
    ProjectInfo(
        id="passwords",
        summary="Random passwords and passphrases",
        name="Password Generator",
        description=(
            "Make strong random passwords or pronounceable passphrases on this PC. Nothing is saved."
        ),
        features=("Random or pronounceable", "Strength shown", "Clipboard auto-clear"),
        group="Extras",
    ),
    ProjectInfo(
        id="jexter",
        summary="Control this PC by typing or talking",
        nav="Assistant BIT",
        name="Local AI Assistant BIT",
        description=(
            "A local assistant for this PC: type commands or hold Space to talk, open apps and "
            "files, switch or close windows, take screenshots, and lock your computer. Optional "
            "local voice and brain; core commands need no model. Early prototype: some features "
            "are not available yet and it can only do a few tools."
        ),
        features=("Commands & hold-Space voice", "Optional local brain", "Screenshot & lock"),
        status="Prototype",
        icon="bit.png",
        group="Extras",
    ),
)
