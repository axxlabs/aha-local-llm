# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Axxlabs Limited
"""Request details (SPEC §4): the first version showed a request's steps as a "[sha's record of this request: …]"
block inside its answer's message, and the model copied it into an answer (2026-11-29). That copy goes from the
answers kept in the context, and from the topics' memory entries."""

from __future__ import annotations

from .common import accounts

BLOCK = "[sha's record of this request:"


def strip(text: str) -> str:
    i = text.find(BLOCK)
    return text if i < 0 else text[:i].rstrip()


def _conv(vault, account):
    path = account / "context.json"
    conv = vault.read_json(path, None) if path.exists() else None
    return path, conv if isinstance(conv, dict) else None


def _carries(conv: dict) -> bool:
    turns = [t for t in conv.get("turns") or [] if t.get("role") == "assistant"]
    return any(BLOCK in str(t.get("content", "")) for t in turns) or any(
        BLOCK in str(e.get("text", "")) for e in conv.get("topics") or []
    )


def needed(vault) -> bool:
    return any((conv := _conv(vault, a)[1]) is not None and _carries(conv) for a in accounts(vault))


def run(vault) -> None:
    for account in accounts(vault):
        path, conv = _conv(vault, account)
        if conv is None or not _carries(conv):
            continue
        for t in conv.get("turns") or []:
            if t.get("role") == "assistant" and isinstance(t.get("content"), str):
                t["content"] = strip(t["content"])
        for e in conv.get("topics") or []:
            if isinstance(e.get("text"), str):
                e["text"] = strip(e["text"])
        vault.write_json(path, conv)
