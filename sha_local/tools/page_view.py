# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Axxlabs Limited
"""The page as the model reads it (SPEC §3.4 "The page the model reads"): Playwright's snapshot, its YAML as it is
less the lines that say nothing, in parts when it's long.

The snapshot is the format models working through Playwright MCP were trained on: roles, names, references,
`/url:` lines, nesting. sha's own view (words and `[label](ref)`, 2026-11 to 2026-12-04) was a quarter of the size
but a format no model had seen, and it lost what nesting says (Google's result titles came apart from their
links, and the model wrote addresses instead). A long page comes in parts it reads on with browser_read_more,
never cut. The harness keeps the whole snapshot for its own checks (refs, labels, sign-in forms, cookie banners)."""

from __future__ import annotations

import re

from ..context import CHARS_PER_TOKEN
from .registry import ToolContext, ToolResult

PART_TOKENS = 8_000  # one part of a long page
PART_CHARS = int(PART_TOKENS * CHARS_PER_TOKEN)
YAML = re.compile(r"```yaml\n(.*?)(?:```|\Z)", re.S)
# Containers with no name, no text and nothing to click: their line says nothing, their children say it all
WRAPPERS = {"generic", "group", "none", "presentation"}
# Leaves that say nothing without a name or a text
EMPTY_LEAVES = WRAPPERS | {"img", "separator"}
ITEM = re.compile(r"^(\s*)- (.*)$")
ROLE = re.compile(r'^(\w+)( "(?:[^"\\]|\\.)*")?((?: \[[^\]]*\])*)(:?)(.*)$')


def prune(snapshot: str) -> str:
    """Playwright's snapshot as it is (its YAML: roles, names, references, `/url:` lines, nesting), less the lines
    that say nothing (2026-12-04, the owner: "YAML consistency must be kept… compress by removing useless lines"; a
    view of sha's own, words and `[label](ref)`, was a format no model had seen, and lost which title a link had):
    a container with no name, no text and nothing to click (`- generic [ref=e12]:`) goes and its children move up
    a level; a leaf with no name and no text (`- generic [ref=e3]`, `- img`) goes. Every other line stays as it is."""
    lines = snapshot.splitlines()
    out: list[str] = []
    dropped: list[int] = []  # the indents of the containers taken out above the current line
    for n, line in enumerate(lines):
        m = ITEM.match(line)
        indent = len(line) - len(line.lstrip())
        while dropped and dropped[-1] >= indent:
            dropped.pop()
        if m:
            body = m.group(2)
            if body.startswith("'") and body.endswith("':"):  # a YAML-quoted key: 'heading "a: b" [ref=e3]':
                body = body[1:-2].replace("''", "'") + ":"
            r = ROLE.match(body)
            if r and not r.group(2) and not r.group(5).strip() and "[cursor=pointer]" not in r.group(3):
                role, has_children = r.group(1), r.group(4) == ":"
                deeper = n + 1 < len(lines) and len(lines[n + 1]) - len(lines[n + 1].lstrip()) > indent
                if role in WRAPPERS and has_children and deeper:
                    dropped.append(indent)
                    continue
                if role in EMPTY_LEAVES and not deeper:
                    continue
        cut = 2 * len(dropped)
        out.append(line[cut:] if line[:cut].strip() == "" else line.lstrip())
    return "\n".join(out)


def view(text: str) -> tuple[str, list[str]]:
    """A browser result for the model: its snapshot pruned, and the parts of a long page after the first."""
    m = YAML.search(text)
    if not m:
        if len(text) > PART_CHARS:  # not a page (a find, a script's output): only the start
            return text[:PART_CHARS] + "\n[… cut to fit]", []
        return text, []
    head, tail = text[: m.start()], text[m.end() :]
    parts = split(prune(m.group(1)), PART_CHARS)
    first = head + "```yaml\n" + parts[0] + "\n```" + tail
    if len(parts) > 1:
        first += more(1, len(parts))
    return first, parts


def split(body: str, size: int) -> list[str]:
    """Whole lines, about `size` characters a part (cut before a shallow item when one comes within a fifth more),
    each part valid YAML: a part that starts inside a block starts with that block's parent lines, as the part
    before had them."""
    parts: list[list[str]] = [[]]
    parents: list[tuple[int, str]] = []  # the lines above the current one, by indent
    n = 0
    for line in body.splitlines():
        indent = len(line) - len(line.lstrip())
        while parents and parents[-1][0] >= indent:
            parents.pop()
        if parts[-1] and n + len(line) + 1 > size and (indent <= 4 or n > size * 1.2):
            parts.append([p for _, p in parents])
            n = sum(len(p) + 1 for p in parts[-1])
        parts[-1].append(line[:size])
        n += len(line) + 1
        if line.rstrip().endswith(":"):
            parents.append((indent, line))
    return ["\n".join(part) for part in parts]


def more(shown: int, total: int) -> str:
    return (
        f"\n[Part {shown} of {total} of this page. The rest isn't shown yet: read it with browser_read_more "
        f"(part {shown + 1}) before you say something isn't on the page.]"
    )


def for_model(ctx: ToolContext, result: ToolResult) -> None:
    """After the harness read the whole page (refs, sign-in forms, banners): what the model gets of it."""
    text, parts = view(result.text)
    result.text = text
    if parts:  # a page with no snapshot (a tab list, a find) leaves the parts of the last page as they were
        ctx.task.page_parts = parts


async def browser_read_more(args: dict, ctx: ToolContext) -> ToolResult:
    parts = ctx.task.page_parts
    try:
        n = int(args.get("part", 2))
    except (TypeError, ValueError):
        n = 2
    if len(parts) < 2:
        return ToolResult("The current page was shown whole: there's no more of it.", error=True)
    if not 2 <= n <= len(parts):
        return ToolResult(f"The current page has parts 1 to {len(parts)}.", error=True)
    tail = more(n, len(parts)) if n < len(parts) else f"\n[Part {n} of {n}: the end of this page.]"
    return ToolResult(f"- Page URL: {ctx.task.page_url}\n```yaml\n{parts[n - 1]}\n```{tail}", kind="page")
