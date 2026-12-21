"""Tests for the shared local search matcher and highlight spans."""

from __future__ import annotations

import unittest

from project_hub.core.search import match_spans, matches, tokens


class SearchTests(unittest.TestCase):
    def test_tokens_split_on_whitespace_and_fold_case(self) -> None:
        self.assertEqual(tokens("  Invoice   MARCH "), ["invoice", "march"])
        self.assertEqual(tokens(""), [])
        self.assertEqual(tokens("   "), [])

    def test_matches_requires_every_word_in_any_order(self) -> None:
        self.assertTrue(matches("Invoice March.txt", "invoice march"))
        self.assertTrue(matches("Invoice March.txt", "MARCH invoice"))
        self.assertTrue(matches("Invoice March.txt", "inv"))
        self.assertFalse(matches("Invoice March.txt", "invoice april"))
        self.assertFalse(matches("Invoice March.txt", "invoice march pdf"))
        self.assertTrue(matches("photo.png Images 2 KB images", "images kb"))
        self.assertTrue(matches("anything", ""))
        self.assertTrue(matches("anything", "   "))

    def test_match_spans_returns_merged_ordered_ranges(self) -> None:
        self.assertEqual(match_spans("Invoice March.txt", "invoice"), [(0, 7)])
        self.assertEqual(match_spans("Invoice March.txt", "march invoice"), [(0, 7), (8, 13)])
        self.assertEqual(match_spans("aXaXa", "x"), [(1, 2), (3, 4)])
        self.assertEqual(match_spans("aaaa", "aa"), [(0, 4)])
        self.assertEqual(match_spans("abcabc", "abc"), [(0, 6)])
        self.assertEqual(match_spans("abc x abc", "abc"), [(0, 3), (6, 9)])
        self.assertEqual(match_spans("Invoice", "zzz"), [])
        self.assertEqual(match_spans("Invoice", ""), [])
        self.assertEqual(match_spans("", "invoice"), [])


if __name__ == "__main__":
    unittest.main()
