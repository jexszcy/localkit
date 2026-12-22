"""Random passwords and pronounceable passphrases from the OS random source (secrets).

Nothing is stored or logged.
"""

from __future__ import annotations

import math
import secrets
import string

SETS = {
    "lower": string.ascii_lowercase,
    "upper": string.ascii_uppercase,
    "digits": string.digits,
    "symbols": "!@#$%^&*()-_=+[]{};:,.?",
}
_LOOKALIKE = set("Il1O0o|")
# Consonant-vowel-consonant syllables stand in for a word list: nothing to bundle or license.
_CONSONANTS = "bcdfghjklmnprstvwz"
_VOWELS = "aeiou"


def _pools(sets: tuple[str, ...], easy_to_read: bool) -> list[str]:
    pools = [SETS[name] for name in sets]
    if easy_to_read:
        pools = ["".join(c for c in pool if c not in _LOOKALIKE) for pool in pools]
    if not pools:
        raise ValueError("Tick at least one kind of character.")
    return pools


def password(length: int, sets: tuple[str, ...], easy_to_read: bool = False) -> str:
    pools = _pools(sets, easy_to_read)
    if length < len(pools):
        raise ValueError("The password is too short to hold every kind you ticked.")
    alphabet = "".join(pools)
    while True:  # redraw until every ticked kind appears; keeps the choice uniform
        result = "".join(secrets.choice(alphabet) for _ in range(length))
        if all(any(c in pool for c in result) for pool in pools):
            return result


def _word() -> str:
    pick = secrets.choice
    return pick(_CONSONANTS) + pick(_VOWELS) + pick(_CONSONANTS) + pick(_VOWELS) + pick(_CONSONANTS)


def passphrase(words: int, separator: str = "-") -> str:
    return separator.join(_word() for _ in range(words))


def password_bits(length: int, sets: tuple[str, ...], easy_to_read: bool = False) -> float:
    return length * math.log2(len("".join(_pools(sets, easy_to_read))))


def passphrase_bits(words: int) -> float:
    return words * math.log2(len(_CONSONANTS) ** 3 * len(_VOWELS) ** 2)


def strength(bits: float) -> str:
    if bits < 50:
        return "weak"
    if bits < 70:
        return "okay"
    return "strong" if bits < 100 else "very strong"
