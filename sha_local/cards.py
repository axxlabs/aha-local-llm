# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Axxlabs Limited
"""Approval cards' states, kept on disk (SPEC §5.3 "A card's life"): `cards.json` per person.

    {"cards": {"<id>": {"id", "topic", "kind", "title", "state", "opened", "closed"?}}}

`state`: "open", then one of CLOSED, once. This module is the only writer of the file and of a topic's
`open_card`: a card is opened here before it's shown, and closed here before anything else happens (the task goes
on, its state is published). A closed card's record stays, so a tap on it later gets its state back, in its topic.
"""

from __future__ import annotations

import time

from . import topics

FILE = "cards.json"
OPEN = "open"
CLOSED = ("approved", "declined", "expired", "stopped", "cancelled")
KEEP = 500  # closed records kept for lookups, the newest


def _load(account) -> dict:
    data = account.vault.read_json(account.dir / FILE, None) or {}
    return dict(data.get("cards") or {})


def _save(account, cards: dict) -> None:
    closed = sorted((c for c in cards.values() if c["state"] != OPEN), key=lambda c: c.get("closed", 0))
    for c in closed[:-KEEP] if len(closed) > KEEP else []:
        del cards[c["id"]]
    account.vault.write_json(account.dir / FILE, {"cards": cards})


def get(account, card_id: str) -> dict | None:
    return _load(account).get(card_id)


def open_cards(account) -> list[dict]:
    return [c for c in _load(account).values() if c["state"] == OPEN]


def open_card(account, card_id: str, topic: int, kind: str, title: str) -> None:
    cards = _load(account)
    cards[card_id] = {"id": card_id, "topic": topic, "kind": kind, "title": title, "state": OPEN, "opened": _now()}
    _save(account, cards)
    if topic:
        topics.update(account, topic, lambda e: {**e, "open_card": card_id})


def close(account, card_id: str, state: str) -> dict | None:
    """Close an open card as `state`. The first close wins: returns the record as it is now (its recorded state),
    or None if there's no such card."""
    assert state in CLOSED, state
    cards = _load(account)
    card = cards.get(card_id)
    if card is None or card["state"] != OPEN:
        return card
    card = {**card, "state": state, "closed": _now()}
    cards[card_id] = card
    _save(account, cards)
    if card.get("topic"):
        topics.update(
            account,
            card["topic"],
            lambda e: {**e, "open_card": None} if e.get("open_card") == card_id else e,
        )
    return card


def clear(account) -> None:
    """Clear history: the cards go with it."""
    (account.dir / FILE).unlink(missing_ok=True)


def _now() -> int:
    return int(time.time())
