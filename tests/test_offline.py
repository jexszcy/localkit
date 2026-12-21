"""Guardrails: runtime source must not import networking or embed URLs."""

from __future__ import annotations

import ast
import re
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src" / "project_hub"
DOWNLOADER = SRC / "core" / "jexter_downloads.py"
UPDATER = SRC / "core" / "updater.py"
NETWORK_MODULES = {DOWNLOADER, UPDATER}  # the only modules allowed to use the network

FORBIDDEN_ROOTS = {
    "aiohttp", "asyncio", "dns", "ftplib", "http", "httplib", "httplib2", "httpx",
    "imaplib", "paramiko", "poplib", "pycurl", "requests", "selectors", "smtplib",
    "socket", "socketserver", "ssl", "telnetlib", "urllib", "urllib2", "urllib3",
    "webbrowser", "websocket", "websockets", "xmlrpc",
}
ALLOWED_PYSIDE = {"QtCore", "QtGui", "QtWidgets"}
URL_PATTERN = re.compile(r"\b(?:https?|ftp|ftps|ws|wss)://", re.IGNORECASE)


class OfflineGuardrailTests(unittest.TestCase):
    def _modules(self) -> list[Path]:
        return sorted(SRC.rglob("*.py"))

    def test_no_network_imports_or_dynamic_imports(self) -> None:
        modules = self._modules()
        self.assertGreater(len(modules), 5)
        for path in modules:
            if path in NETWORK_MODULES:
                continue  # BIT's approved downloads and the optional update check
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        root = alias.name.split(".")[0]
                        self.assertNotIn(root, FORBIDDEN_ROOTS, f"{path.name}:{node.lineno} imports {alias.name}")
                elif isinstance(node, ast.ImportFrom) and node.module:
                    root = node.module.split(".")[0]
                    self.assertNotIn(root, FORBIDDEN_ROOTS, f"{path.name}:{node.lineno} imports {node.module}")
                elif isinstance(node, ast.Call):
                    name = node.func.id if isinstance(node.func, ast.Name) else getattr(node.func, "attr", "")
                    self.assertNotIn(name, {"__import__", "import_module"}, f"{path.name}:{node.lineno} dynamic import")

    def test_only_core_gui_widgets_qt_modules_are_imported(self) -> None:
        for path in self._modules():
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("PySide6"):
                    parts = node.module.split(".")
                    self.assertEqual(parts[0], "PySide6")
                    self.assertGreaterEqual(len(parts), 2, f"{path.name}:{node.lineno} has vague PySide6 import")
                    self.assertIn(parts[1], ALLOWED_PYSIDE, f"{path.name}:{node.lineno} imports {node.module}")
                elif isinstance(node, ast.Import):
                    for alias in node.names:
                        if alias.name.startswith("PySide6"):
                            self.assertIn(alias.name.split(".")[1], ALLOWED_PYSIDE)

    def test_no_embedded_urls(self) -> None:
        for path in self._modules():
            if path in NETWORK_MODULES:
                continue
            text = path.read_text(encoding="utf-8")
            match = URL_PATTERN.search(text)
            self.assertIsNone(match, f"{path.name} contains a URL-like literal: {match.group(0) if match else ''}")

    def test_only_the_network_modules_use_the_network(self) -> None:
        for module in NETWORK_MODULES:
            self.assertTrue(module.is_file())
            tree = ast.parse(module.read_text(encoding="utf-8"), filename=str(module))
            imported = {
                alias.name.split(".")[0]
                for node in ast.walk(tree)
                if isinstance(node, ast.Import)
                for alias in node.names
            } | {
                node.module.split(".")[0]
                for node in ast.walk(tree)
                if isinstance(node, ast.ImportFrom) and node.module
            }
            self.assertIn("urllib", imported)
            self.assertFalse(imported & (FORBIDDEN_ROOTS - {"urllib"}), module.name)
            for url in URL_PATTERN.findall(module.read_text(encoding="utf-8")):
                self.assertEqual(url.casefold(), "https://")

    def test_runtime_dependencies_stay_minimal(self) -> None:
        pyproject = (SRC.parent.parent / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn("PySide6==6.12.1", pyproject)
        self.assertIn("pypdf==6.21.4", pyproject)
        for banned in ("requests", "httpx", "aiohttp", "openai", "anthropic", "google-genai"):
            self.assertNotIn(banned, pyproject)


if __name__ == "__main__":
    unittest.main()
