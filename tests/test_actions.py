# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Axxlabs Limited
"""The person's own actions: the same from Settings and from a chat command, each audited (SPEC §5.4, §5.8)."""

import json

from aha_local import actions
from aha_local.tools import memory


def audited(account) -> list[dict]:
    return [json.loads(r) for r in account.vault.records(account.dir / "audit.jsonl")]


def test_settings_and_chat_forget_the_same_way_and_both_are_audited(accounts):
    fe = accounts.create("Test Person")
    fact = memory.add_fact(fe, "Prefers window seats")
    assert actions.forget_memory(fe, fact["id"], "settings") and actions.memories(fe) == []
    from aha_local.tools import trust

    trust.seen(fe, "open:waitrose.com")
    assert actions.set_trust(fe, "open:waitrose.com", True, "security")
    assert not actions.set_trust(fe, "open:never-seen.example", True, "security")  # only a card that came up
    lines = [{k: v for k, v in e.items() if k != "ts"} for e in audited(fe)]
    assert {"memory_forgotten": fact["id"], "via": "settings"} in lines
    assert {"trusted": "open:waitrose.com", "via": "security"} in lines


def test_a_topic_entry_is_forgotten_like_a_fact(accounts):
    import time

    from aha_local import context

    fe = accounts.create("Test Person")
    context.save_topic(fe, 7, "Evri parcel", "Tracking H01ABC123", time.time())
    assert [t["title"] for t in actions.topics(fe)] == ["Evri parcel"]
    assert actions.forget_memory(fe, "t7", "settings") and actions.topics(fe) == []
    assert {"memory_forgotten": "t7", "via": "settings"} in [
        {k: v for k, v in e.items() if k != "ts"} for e in audited(fe)
    ]


async def test_forgetting_a_site_forgets_its_whole_record(accounts):
    """SPEC §3.4: one Forget per site: its sign-in. Trust is Security's, and stays."""
    from types import SimpleNamespace

    from aha_local.tools import trust

    fe = accounts.create("Test Person")
    trust.seen(fe, "open:waitrose.com")
    trust.set_trusted(fe, "open:waitrose.com", True)
    browser = actions.Browser(SimpleNamespace(browser=None))
    await browser.forget_site(fe, "www.waitrose.com", "settings")
    assert trust.trusted(fe) == {"open:waitrose.com"}
    assert await browser.listing(fe) == []
