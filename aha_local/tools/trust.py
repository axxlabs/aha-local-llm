# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Axxlabs Limited
"""Security (SPEC §5.7): every kind of card and where it goes ("message: Natalia", "browse: waitrose.com"),
counted each time one comes up, shown or skipped; the person ticks one as trusted and it stops asking.

A card's key is guard.allow_key: the kind of action and its destination (a site, a chat, the people an email
goes to). Trust is set only by the person, from the app's Security pane (e2e/channel.py): no tool, argument or
message from the model reaches `set_trusted`. Kept encrypted in the account's own folder.
"""

from __future__ import annotations

import time

from ..accounts import Account

FILE = "security.json"
MAX_KEYS = 500
MAX_KEY = 600

# A key's kind, as the person reads it
KINDS = {"open": "browse", "type": "type", "message": "message", "search": "search"}


def _load(account: Account) -> dict:
    path = account.dir / FILE
    data = account.vault.read_json(path, None) if path.exists() else None
    keys = data.get("keys") if isinstance(data, dict) else None
    return {k: v for k, v in (keys or {}).items() if isinstance(k, str) and isinstance(v, dict)}


def _save(account: Account, keys: dict) -> None:
    account.vault.write_json(account.dir / FILE, {"keys": keys})


def trusted(account: Account) -> set[str]:
    return {k for k, v in _load(account).items() if v.get("trusted")}


def seen(account: Account, key: str) -> None:
    """A card for `key` came up (shown, or skipped because it's trusted): counted."""
    if not key or len(key) > MAX_KEY:
        return
    keys = _load(account)
    entry = keys.get(key, {})
    if not entry and len(keys) >= MAX_KEYS:  # full: the least used, untrusted, makes room
        spare = [k for k, v in keys.items() if not v.get("trusted")]
        if not spare:
            return
        del keys[min(spare, key=lambda k: (keys[k].get("n", 0), keys[k].get("last", 0)))]
    keys[key] = {**entry, "n": int(entry.get("n", 0)) + 1, "last": int(time.time())}
    _save(account, keys)


def set_trusted(account: Account, key: str, on: bool) -> bool:
    """The person's tick. False for a key no card ever had."""
    keys = _load(account)
    if key not in keys:
        return False
    keys[key] = {**keys[key], "trusted": on}
    _save(account, keys)
    return True


def label(key: str) -> tuple[str, str]:
    """(kind, destination) for the person: ("message", "Natalia · whatsapp.com"), ("browse", "waitrose.com"),
    ("email", "sam@example.com"), ("memory", "")."""
    kind, _, rest = key.partition(":")
    if kind == "message":
        site, _, chat = rest.partition(":")
        return "message", f"{chat} · {site}" if chat else site
    if kind == "search":
        return "search", "Google"
    return KINDS.get(kind, kind.replace("_", " ")), rest.replace(",", ", ")


def listing(account: Account) -> list[dict]:
    """The Security pane: the most used first."""
    out = []
    for key, v in _load(account).items():
        kind, to = label(key)
        out.append(
            {
                "key": key,
                "kind": kind,
                "to": to,
                "count": int(v.get("n", 0)),
                "last": int(v.get("last", 0)),
                "trusted": bool(v.get("trusted")),
            }
        )
    return sorted(out, key=lambda e: (-e["count"], -e["last"], e["key"]))
