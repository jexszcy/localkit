"""Shared data types for Files Organizer."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from pathlib import Path


class OrganizerError(Exception):
    """A user-facing problem that prevents an organizer action."""


class PlanCancelled(Exception):
    """Raised internally when a background plan is superseded."""


class OrganizationMode(str, Enum):
    CONTENT = "content"
    FILE_TYPE = "file_type"
    EXTENSION = "extension"
    NAME = "name"
    MODIFIED = "modified"
    SIZE = "size"


MODE_LABELS: dict[OrganizationMode, str] = {
    OrganizationMode.CONTENT: "Content & meaning (local)",
    OrganizationMode.FILE_TYPE: "File type",
    OrganizationMode.EXTENSION: "File extension",
    OrganizationMode.NAME: "File name (A–Z)",
    OrganizationMode.MODIFIED: "Date modified (year–month)",
    OrganizationMode.SIZE: "File size",
}

MODE_DESCRIPTIONS: dict[OrganizationMode, str] = {
    OrganizationMode.CONTENT: (
        "Reads the text inside files on this computer and groups them by what they are for, "
        "such as invoices, contracts, résumés, recipes, or reports. Files without readable "
        "text fall back to their format."
    ),
    OrganizationMode.FILE_TYPE: (
        "Broad kinds: Documents, Spreadsheets, Images, Audio, Video, and more."
    ),
    OrganizationMode.EXTENSION: (
        "One folder per exact extension, such as PDF, DOCX, or JPG."
    ),
    OrganizationMode.NAME: (
        "Alphabetical folders by the first letter or number of each file name."
    ),
    OrganizationMode.MODIFIED: (
        "Folders named by the year and month each file was last modified."
    ),
    OrganizationMode.SIZE: (
        "Five folders, from files under 100 KB up to files of 100 MB and over."
    ),
}


@dataclass(frozen=True)
class FileEntry:
    path: Path
    name: str
    size: int
    modified: float
    extension: str


@dataclass(frozen=True)
class FolderEntry:
    path: Path
    name: str
    modified: float


@dataclass(frozen=True)
class TreeEntry:
    """A file or folder somewhere under the chosen root (breadth-first tree scan)."""

    path: Path
    relative: str
    name: str
    is_dir: bool
    size: int
    modified: float


@dataclass(frozen=True)
class SkippedEntry:
    name: str
    reason: str


@dataclass(frozen=True)
class DirectoryListing:
    root: Path
    files: tuple[FileEntry, ...]
    folders: tuple[FolderEntry, ...]
    skipped: tuple[SkippedEntry, ...] = ()


@dataclass(frozen=True)
class PlannedMove:
    source: Path
    group: str
    target: Path
    reason: str


@dataclass(frozen=True)
class OrganizationPlan:
    root: Path
    mode: OrganizationMode
    moves: tuple[PlannedMove, ...]
    skipped_count: int = 0

    @property
    def groups(self) -> tuple[str, ...]:
        """Destination folder names in plan order, without duplicates."""
        return tuple(dict.fromkeys(move.target.parent.name for move in self.moves))

    @property
    def file_count(self) -> int:
        return len(self.moves)

    @property
    def folder_count(self) -> int:
        return len(self.groups)
