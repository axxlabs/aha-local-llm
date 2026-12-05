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


def fake_host(root, swaps="", disk="[disabled]", cmdline="ro quiet", core="core", coredump=None):
    files = {
        "proc/swaps": "Filename\tType\tSize\tUsed\tPriority\n" + swaps,
        "sys/power/disk": disk + "\n",
        "proc/cmdline": cmdline + "\n",
        "proc/sys/kernel/core_pattern": core + "\n",
    }
    files.update(coredump or {})
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)


def test_exposure_warnings_name_what_reaches_a_disk_unencrypted(tmp_path, monkeypatch):
    """SPEC §3.8.1: swap, hibernation, core dumps and the data folder on a plain disk are warnings."""
    from pathlib import Path

    from sha_local import cli

    encrypted = {"/dev/dm-1", "/secure"}
    monkeypatch.setattr(cli, "disk_encrypted", lambda p: any(str(p).startswith(e) for e in encrypted))
    monkeypatch.setattr(cli, "HOST", tmp_path)

    def labels(**kw):
        fake_host(tmp_path, **kw)
        return [label for label, _ in cli.exposure_warnings(Path("/secure/data"))]

    assert labels(swaps="/dev/zram0 partition 8 0 100\n/dev/dm-1 partition 8 0 -2\n") == []
    assert labels(swaps="/swap\\040file file 8 0 -2\n") == ["swap /swap file isn't encrypted"]
    assert labels(disk="[platform] shutdown reboot suspend") == ["hibernation is possible"]
    assert labels(cmdline="ro resume=UUID=1234 quiet") == ["hibernation is possible"]
    assert labels(cmdline="ro noresume=1") == []

    pipe = "|/usr/lib/systemd/systemd-coredump %P %u"
    assert labels(core=pipe) == ["core dumps are kept unencrypted in /var/lib/systemd/coredump"]
    conf = {"etc/systemd/coredump.conf.d/50-sha.conf": "[Coredump]\nStorage=none\n"}
    assert labels(core=pipe, coredump=conf) == []
    (tmp_path / "etc/systemd/coredump.conf.d/50-sha.conf").unlink()
    conf = {"usr/lib/systemd/coredump.conf": "[Coredump]\n#Storage=external\nStorage=journal\n"}
    assert labels(core=pipe, coredump=conf) == ["core dumps are kept unencrypted in /var/log/journal"]
    (tmp_path / "usr/lib/systemd/coredump.conf").unlink()
    assert labels(core="|/usr/share/apport/apport %p") == []  # another handler: not known where it keeps them
    assert labels(core="/var/crash/core.%e") == ["core dumps are kept unencrypted in /var/crash"]
    assert labels(core="/secure/cores/core.%e") == []
    assert labels(core="core") == []  # the crashing program's own folder: the data folder's disk

    encrypted.clear()
    assert labels() == ["core dumps are kept unencrypted in /secure/data", "data folder isn't on an encrypted disk"]


def test_preflight_and_doctor_print_the_exposure_warnings(tmp_path, monkeypatch, capsys):
    """Warnings, not failures: preflight's exit depends on its checks alone."""
    import pytest

    from sha_local import cli

    monkeypatch.setattr(cli, "preflight_checks", lambda models, model: [("podman", True, "")])
    monkeypatch.setattr(cli, "exposure_warnings", lambda data: [("hibernation is possible", "disable it")])
    monkeypatch.setattr(cli.subprocess, "run", lambda *a, **kw: type("R", (), {"returncode": 0})())

    class Args:
        models = str(tmp_path)
        model = None

    with pytest.raises(SystemExit) as e:
        cli.cmd_preflight(Args())
    assert e.value.code == 0
    assert "warn hibernation is possible\n     disable it" in capsys.readouterr().out
