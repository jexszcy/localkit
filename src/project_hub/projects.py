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


PROJECTS: tuple[ProjectInfo, ...] = (
    ProjectInfo(
        id="files-organizer",
        name="Files Organizer",
        description=(
            "Sort any folder’s files by content and meaning, file type, extension, name, "
            "date, or size. Preview every move first, and undo the last batch anytime."
        ),
        features=("Content-aware grouping", "Preview before moving", "Undo last batch"),
    ),
    ProjectInfo(
        id="notes",
        name="Rich Notes",
        description=(
            "A rich-text notebook for notes, to-dos, and checklists, with headings, lists, "
            "highlighting, and formatting. Every note is saved in a local database on this PC."
        ),
        features=("Rich text & checklists", "Autosave as you type", "Local SQLite storage"),
    ),
    ProjectInfo(
        id="file-converter",
        name="File Converter",
        description=(
            "Convert spreadsheets, documents, and images between common formats on this PC: "
            "CSV to Excel, Word to PDF, PDF to Word, PNG to JPG, and more."
        ),
        features=("CSV ↔ Excel", "Word ↔ PDF", "PNG, JPG, BMP, WebP"),
    ),
    ProjectInfo(
        id="archive-manager",
        name="Archive Manager",
        description=(
            "Zip files and folders into new archives, look inside ZIP and TAR archives, "
            "extract everything or just what you select, and add or remove items in ZIPs."
        ),
        features=("Create ZIP archives", "Browse & extract", "Edit ZIP contents"),
    ),
    ProjectInfo(
        id="cleaner",
        name="Storage Cleaner",
        description=(
            "See every installed app with its size and install date, and every file and folder "
            "sorted by size. Tick what you don't need, confirm, and it is uninstalled or deleted "
            "for good, leftovers included. System and sensitive items are never listed."
        ),
        features=("Apps by size & date", "Biggest files first", "Permanent, confirmed delete"),
    ),
    ProjectInfo(
        id="optimizer",
        name="Machine Optimizer",
        description=(
            "One click for routine PC maintenance: clears Temp, Prefetch, browser and crash caches, "
            "flushes DNS, repairs the Windows image and system files, checks the disk, and optimizes "
            "drives. Only caches are deleted; every step is safe to repeat."
        ),
        features=("One-click tune-up", "Cache cleanup", "DISM, SFC & disk check"),
    ),
    ProjectInfo(
        id="monitor",
        name="Hardware Monitor",
        description=(
            "See what this PC is doing right now: live CPU and memory gauges, a 60-second activity "
            "chart, free space on every drive, system details, and the programs using the most memory."
        ),
        features=("Live CPU & RAM gauges", "Activity chart", "Drives & top processes"),
    ),
    ProjectInfo(
        id="jexter",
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
    ),
)
