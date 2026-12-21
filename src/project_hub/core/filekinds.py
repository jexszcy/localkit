"""File classification tables shared by the organizer and the UI."""

from __future__ import annotations

import unicodedata
from pathlib import Path

BROAD_TYPE_ORDER: tuple[str, ...] = (
    "Documents",
    "Spreadsheets",
    "Presentations",
    "Data & Tables",
    "Images",
    "Audio",
    "Video",
    "Ebooks & Reading",
    "Code & Technical",
    "Archives & Backups",
    "Fonts",
    "Programs & Installers",
    "Other Files",
)

_TYPE_EXTENSIONS: dict[str, set[str]] = {
    "Documents": {
        "pdf", "doc", "docx", "docm", "dot", "dotx", "odt", "rtf", "txt", "text",
        "md", "markdown", "rst", "tex", "pages", "wps", "wpd",
    },
    "Spreadsheets": {
        "xls", "xlsx", "xlsm", "xlsb", "xltx", "ods", "numbers", "csv", "tsv",
    },
    "Presentations": {"ppt", "pptx", "pptm", "pps", "ppsx", "odp", "key"},
    "Images": {
        "jpg", "jpeg", "png", "gif", "bmp", "webp", "tif", "tiff", "svg", "heic",
        "heif", "raw", "cr2", "cr3", "nef", "arw", "dng", "psd", "ai", "eps", "ico",
        "avif",
    },
    "Audio": {
        "mp3", "wav", "flac", "aac", "ogg", "oga", "m4a", "wma", "opus", "aiff",
        "aif", "mid", "midi", "amr",
    },
    "Video": {
        "mp4", "m4v", "mkv", "avi", "mov", "wmv", "webm", "mpg", "mpeg", "flv",
        "3gp", "mts", "m2ts",
    },
    "Archives & Backups": {
        "zip", "rar", "7z", "tar", "gz", "bz2", "xz", "zst", "tgz", "iso", "cab",
        "bak", "old", "tmp", "dmp",
    },
    "Ebooks & Reading": {"epub", "mobi", "azw", "azw3", "fb2", "djvu", "cbz", "cbr", "ibooks"},
    "Code & Technical": {
        "py", "pyw", "pyi", "js", "mjs", "cjs", "ts", "tsx", "jsx", "java", "c",
        "h", "cc", "cpp", "cxx", "hpp", "hh", "cs", "go", "rs", "rb", "php",
        "swift", "kt", "kts", "scala", "lua", "pl", "pm", "r", "sh", "bash", "zsh",
        "fish", "ps1", "psm1", "bat", "cmd", "sql", "html", "htm", "xhtml", "css",
        "scss", "sass", "less", "vue", "svelte", "ipynb", "gradle", "dart", "ex",
        "exs", "erl", "hs", "clj", "groovy", "asm", "vb", "vbs", "fs", "fsx",
    },
    "Data & Tables": {
        "json", "jsonl", "ndjson", "xml", "yaml", "yml", "toml", "ini", "cfg",
        "conf", "env", "properties", "log", "db", "sqlite", "sqlite3", "mdb",
        "accdb", "parquet", "avro", "orc", "dat", "dbf",
    },
    "Fonts": {"ttf", "otf", "ttc", "woff", "woff2", "fon", "fnt"},
    "Programs & Installers": {
        "exe", "msi", "msix", "appx", "appxbundle", "dll", "sys", "com", "scr",
        "cpl", "ocx", "drv", "deb", "rpm", "dmg", "pkg", "mpkg", "apk", "ipa",
        "jar", "war", "ear", "so", "dylib", "bin",
    },
}

_EXTENSION_TYPE: dict[str, str] = {
    ext: type_name for type_name, extensions in _TYPE_EXTENSIONS.items() for ext in extensions
}

_CODE_FILENAMES = {
    "dockerfile", "makefile", "cmakelists.txt", "gemfile", "rakefile", "procfile",
    "justfile", "vagrantfile",
}

# Types whose files are binary/media: content mode falls back to the format without reading bytes.
UNREADABLE_TYPES = {
    "Images", "Audio", "Video", "Archives & Backups", "Fonts",
    "Programs & Installers", "Code & Technical",
}

_COMPOUND_SUFFIXES = (".tar.gz", ".tar.bz2", ".tar.xz", ".tar.zst")

SIZE_BUCKETS: tuple[tuple[int, str, str], ...] = (
    (100 * 1024, "01 - Under 100 KB", "under 100 KB"),
    (1024 * 1024, "02 - 100 KB to 1 MB", "100 KB to 1 MB"),
    (10 * 1024 * 1024, "03 - 1 MB to 10 MB", "1 MB to 10 MB"),
    (100 * 1024 * 1024, "04 - 10 MB to 100 MB", "10 MB to 100 MB"),
)


def file_extension(path: Path) -> str:
    """Lower-case extension without the dot; recognises .tar.* as one extension."""
    lower = path.name.lower()
    for compound in _COMPOUND_SUFFIXES:
        if lower.endswith(compound) and len(lower) > len(compound):
            return compound[1:]
    return path.suffix.lower().lstrip(".")


def broad_file_type(path: Path) -> str:
    """Return the broad kind used by the 'File type' grouping and content fallbacks."""
    lower_name = path.name.lower()
    if lower_name in _CODE_FILENAMES:
        return "Code & Technical"
    return _EXTENSION_TYPE.get(file_extension(path), "Other Files")


def name_bucket(name: str) -> str:
    """Bucket a file name into A–Z, 0-9, or # using its first meaningful character."""
    stripped = name.lstrip()
    if not stripped:
        return "#"
    first = unicodedata.normalize("NFKD", stripped[0]).encode("ascii", "ignore").decode("ascii")
    if not first:
        return "#"
    if first.isascii() and first.isalpha():
        return first.upper()
    if first.isdigit():
        return "0-9"
    return "#"


def size_bucket(size: int) -> tuple[str, str]:
    """Return (folder name, human description) for a byte size."""
    for upper_bound, folder, description in SIZE_BUCKETS:
        if size < upper_bound:
            return folder, description
    return "05 - 100 MB and over", "100 MB and over"


def format_size(num_bytes: int) -> str:
    """Human-readable binary file size."""
    if num_bytes < 1024:
        return f"{num_bytes} B"
    value = float(num_bytes)
    for unit in ("KB", "MB", "GB", "TB"):
        value /= 1024.0
        if value < 1024.0 or unit == "TB":
            return f"{value:.0f} {unit}" if value >= 100 else f"{value:.1f} {unit}"
    return f"{num_bytes} B"
