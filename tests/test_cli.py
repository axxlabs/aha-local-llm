# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Axxlabs Limited
"""`sha` on the computer."""

from __future__ import annotations


def test_install_when_idle_waits_for_a_topic_checking_on_its_own(monkeypatch):
    """2026-11-30: a restart cut a topic's check off two seconds before it reported."""
    from sha_local import cli

    status = {"running": 0, "checks": 1, "cards": 0, "idle": 900}
    monkeypatch.setattr(cli, "admin", lambda req: status)
    assert not cli.idle_now(300)
    status["checks"] = 0
    assert cli.idle_now(300)
    status["cards"] = 1
    assert not cli.idle_now(300)
