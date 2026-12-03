# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Axxlabs Limited
"""Security by destination (SPEC §5.7): where each action goes, and the trust each needs."""

from __future__ import annotations

from sha_local.policy.gate import Action
from sha_local.tools import trust


def test_where_actions_go_and_what_they_need():
    assert trust.dests(Action("open", "waitrose.com", "https://waitrose.com/")) == [("site:waitrose.com", "read")]
    assert trust.dests(Action("type", "waitrose.com")) == [("site:waitrose.com", "write")]
    assert trust.dests(Action("send", "whatsapp.com", chat="Natalia")) == [("chat:whatsapp.com:Natalia", "message")]
    assert trust.dests(Action("send", "whatsapp.com")) == []  # no chat named: never trusted
    assert trust.dests(Action("type", "whatsapp.com")) == []  # typing on a chat site: never trusted
    two = trust.dests(Action("send", what="email", to=("Sam@x.com", "ana@x.com")))
    assert two == [("email:sam@x.com", "message"), ("email:ana@x.com", "message")]
    invite = trust.dests(Action("send", what="calendar_change", to=("sam@x.com",)))
    assert invite == [("calendar", "allow"), ("email:sam@x.com", "message")]
    assert trust.dests(Action("send", what="email_archive")) == [("email_archive", "allow")]
    assert trust.dests(Action("search")) == [("search", "allow")]


def test_levels_cover_the_ones_below_and_every_place_must_be_trusted(accounts):
    fe = accounts.create("Fe")
    site = [("site:waitrose.com", "read")]
    trust.seen(fe, [*site, ("email:sam@x.com", "message"), ("email:ana@x.com", "message")])
    trust.set_level(fe, "site:waitrose.com", "write")
    assert trust.trusted(fe, site) and trust.trusted(fe, [("site:waitrose.com", "write")])  # write covers read
    trust.set_level(fe, "email:sam@x.com", "message")
    assert trust.trusted(fe, [("email:sam@x.com", "message")])
    assert not trust.trusted(fe, [("email:sam@x.com", "message"), ("email:ana@x.com", "message")])  # Ana asks
    assert not trust.trusted(fe, [])
    assert trust.label("chat:whatsapp.com:Natalia") == ("Natalia", "whatsapp.com")
    assert trust.label("email_archive") == ("Email: archive", "")


def test_the_same_person_on_two_channels_is_one_row_and_can_be_split_again(accounts):
    fe = accounts.create("Fe")
    chat, mail, site = "chat:whatsapp.com:Natalia X", "email:natalia@x.com", "site:waitrose.com"
    for d in (chat, chat, mail, site):
        trust.seen(fe, [(d, "message" if d != site else "read")])
    trust.set_level(fe, chat, "message")
    assert not trust.link(fe, mail, site) and not trust.link(fe, mail, "email:never@x.com")  # people a card went to
    assert trust.link(fe, mail, chat)
    assert not trust.trusted(fe, [(mail, "message")])  # linked at the lower of the two: Always ask
    trust.set_level(fe, mail, "message")  # set on either, it's the person's
    assert trust.trusted(fe, [(mail, "message")]) and trust.trusted(fe, [(chat, "message")])
    [row] = [e for e in trust.listing(fe) if e["dest"] == chat]
    assert row["count"] == 3 and row["how"] == "whatsapp.com, email" and row["person"]
    assert [m["dest"] for m in row["members"]] == [chat, mail]
    assert len(trust.listing(fe)) == 2
    # Undone: the address is its own row again, asking; the chat keeps the trust
    assert trust.unlink(fe, mail)
    assert not trust.trusted(fe, [(mail, "message")]) and trust.trusted(fe, [(chat, "message")])
    assert len(trust.listing(fe)) == 3 and not trust.unlink(fe, mail)
    # Unlinking the row others joined: the next one takes the group and its trust
    trust.link(fe, mail, chat)
    trust.set_level(fe, chat, "message")
    assert trust.unlink(fe, chat)
    assert trust.trusted(fe, [(mail, "message")]) and not trust.trusted(fe, [(chat, "message")])


def test_each_subdomain_is_its_own_site():
    """2026-12-01, the person's call: web.whatsapp.com and mail.google.com are rows of their own; www. is the site."""
    from sha_local.policy.browser import open_action

    assert trust.dests(open_action("https://web.whatsapp.com/")) == [("site:web.whatsapp.com", "read")]
    assert trust.dests(open_action("https://www.waitrose.com/x")) == [("site:waitrose.com", "read")]
    assert trust.dests(Action("type", "google.com", host="docs.google.com")) == [("site:docs.google.com", "write")]
    assert trust.dests(Action("type", "google.com")) == [("site:google.com", "write")]  # no host read: the site


async def test_a_public_post_needs_the_sites_post_level():
    """SHA-21 (2026-12-03): a site's levels are read, write (privately) and post (publicly), each covering the ones
    before; a public post skips its card only where the person chose "post"."""
    from sha_local.policy.gate import Action
    from sha_local.tools import trust

    post = Action("send", "x.com", what="post", chat="Public posts", host="x.com")
    assert trust.dests(post) == [("site:x.com", "post")]
    assert trust.levels_of("site:x.com") == ("ask", "read", "write", "post")
    form = Action("type", "x.com", host="x.com")
    assert trust.dests(form) == [("site:x.com", "write")]
