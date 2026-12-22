"""Tests for Project Hub."""
import os

# Tests use the built-in converters; they never start Microsoft Office.
os.environ.setdefault("LOCALKIT_NO_OFFICE", "1")
