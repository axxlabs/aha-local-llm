# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Axxlabs Limited
"""The app's topic filter (SPEC §7.4 "Filter"): over the whole history, by topic, with counts."""

from __future__ import annotations

from aha_local import search, topics


def test_topics_match_by_content_and_title_with_counts(accounts):
    fe = accounts.create("Fe")
    a = topics.new(fe, title="Dinner with Natalia")
    b = topics.new(fe, title="Parcel")
    c = topics.new(fe, title="Café booking")
    for item in (
        {"t": "msg", "role": "me", "text": "Book the café on Friday", "topic": c},
        {"t": "msg", "role": "aha", "text": "Booked: Café Rouge, Friday 8pm", "topic": c},
        {"t": "act", "text": "Searched Google for cafe rouge", "topic": c},
        {"t": "msg", "role": "aha", "text": "Your parcel is out for delivery", "topic": b},
        {
            "t": "approval",
            "title": "Send this email?",
            "fields": [{"label": "To", "value": "natalia@x.com"}],
            "topic": a,
        },
        {
            "t": "approval",
            "title": "Sign in",
            "fields": [{"label": "Password", "value": "cafe1", "kind": "secret"}],
            "topic": b,
        },
    ):
        fe.transcript({"kind": "item", "item": {**item, "seq": fe.next_seq()}})
    assert search.matches(fe, "CAFE") == [{"topic": c, "count": 3}]  # accents and case don't matter
    assert search.matches(fe, "cafe friday") == [{"topic": c, "count": 2}]  # every word, in one item
    assert search.matches(fe, "natalia") == [{"topic": a, "count": 1}]  # a card's fields; its title matched too
    assert search.matches(fe, "dinner") == [{"topic": a, "count": 0}]  # the title alone: shown, no count
    assert search.matches(fe, "cafe1") == []  # never what was typed into a secret field
    assert search.matches(fe, "   ") == []
