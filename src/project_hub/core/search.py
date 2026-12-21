"""Small local text matcher shared by the search boxes (case-insensitive, every word must match)."""

from __future__ import annotations


def tokens(query: str) -> list[str]:
    return [token.casefold() for token in query.split() if token]


def matches(text: str, query: str) -> bool:
    """True when every word in query appears in text (any order, any case). Empty query matches all."""
    haystack = text.casefold()
    return all(token in haystack for token in tokens(query))


def match_spans(text: str, query: str) -> list[tuple[int, int]]:
    """Merged (start, end) ranges of every query word inside text, for highlighting."""
    lowered = text.lower()
    spans: list[tuple[int, int]] = []
    for token in (word.lower() for word in query.split() if word):
        start = 0
        while True:
            found = lowered.find(token, start)
            if found == -1:
                break
            spans.append((found, found + len(token)))
            start = found + len(token)
    spans.sort()
    merged: list[tuple[int, int]] = []
    for start, end in spans:
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged
