# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Axxlabs Limited
"""The app's topic filter (SPEC §7.4 "Filter"): which topics match some words, and how many of their items do,
over the person's whole history on the computer (the device keeps only days of it). Never the model's: the
person's own search, answered by code."""

from __future__ import annotations

import unicodedata

from . import topics

MAX_QUERY = 100


def fold(text: str) -> str:
    """Lower case, accents off: "Café" finds "cafe"."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).casefold()


def words_of(query: str) -> list[str]:
    return [w for w in fold(" ".join(str(query or "").split())[:MAX_QUERY]).split() if w]


def item_text(item: dict) -> str:
    """What a person reads in a chat item: a message, a ✓ line, a card's title and fields."""
    t = item.get("t")
    if t in ("msg", "act"):
        return str(item.get("text", ""))
    if t == "approval":
        fields = item.get("fields") or []
        values = " ".join(str(f.get("value", "")) for f in fields if isinstance(f, dict) and f.get("kind") != "secret")
        return f"{item.get('title', '')} {values}"
    return ""


def matches(account, query: str) -> list[dict]:
    """[{"topic", "count"}]: each topic whose title or items have every word; `count`, its items that do."""
    words = words_of(query)
    if not words:
        return []
    has = lambda text: all(w in fold(text) for w in words)  # noqa: E731
    counts: dict[int, int] = {}
    for item in account.items():
        n = item.get("topic")
        if isinstance(n, int) and n > 0 and (text := item_text(item)) and has(text):
            counts[n] = counts.get(n, 0) + 1
    for entry in topics.all_topics(account):
        if entry["n"] not in counts and has(str(entry.get("title", ""))):
            counts[entry["n"]] = 0  # its title matches: shown, with no count
    return [{"topic": n, "count": c} for n, c in sorted(counts.items())]
