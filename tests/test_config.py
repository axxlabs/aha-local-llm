# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Axxlabs Limited
"""Configuration (SPEC §3.7)."""


def test_every_setting_has_one_default_the_template_the_loader_and_config_agree(tmp_path):
    """Review: defaults were written three times (template, loader, dataclass); now only in SETTINGS."""
    from sha_local.config import DEFAULT_TOML, SETTINGS, Config, settings_toml

    text = DEFAULT_TOML.format(
        gateway_url="wss://g/v1/computer",
        pin="p",
        app_url="https://a",
        name="Home",
        timezone="Europe/London",
        language="en-GB",
        models_dir="/m",
        device="gpu",
        settings=settings_toml(),
    )
    path = tmp_path / "config.toml"
    path.write_text(text)
    loaded, built = Config.load(path), Config(gateway_url="x", gateway_pin="y")
    for s in SETTINGS:
        assert f"{s.key} = " in text, s.key
        assert getattr(loaded, s.field) == getattr(built, s.field), s.key
    path.write_text(text.replace("max_model_calls_per_task = 40", "max_model_calls_per_task = 15"))
    assert Config.load(path).max_model_calls == 15


def test_install_when_idle_waits_for_quiet_and_only_one_waits(tmp_path, monkeypatch, capsys):
    """Review: deploy waiters stacked up and an old one restarted the agent later; now one, building at the end."""
    import fcntl
    from types import SimpleNamespace

    from sha_local import cli

    monkeypatch.setattr(cli, "HOME_DATA", tmp_path)
    monkeypatch.setattr(cli, "IDLE_POLL", 0)
    states = iter(
        [
            {"running": 1, "cards": 0, "idle": 999},  # a task running
            {"running": 0, "cards": 1, "idle": 999},  # a card waiting
            {"running": 0, "cards": 0, "idle": 10},  # just used
            {"running": 0, "cards": 0, "idle": 200},  # quiet: build
            {"running": 0, "cards": 0, "idle": 210},  # still quiet after the build: restart
        ]
    )
    built, restarted = [], []
    monkeypatch.setattr(cli, "admin", lambda req: next(states))
    monkeypatch.setattr(cli, "install", lambda: built.append(1))
    monkeypatch.setattr(cli.subprocess, "run", lambda cmd, check=True: restarted.append(cmd))
    cli.cmd_install(SimpleNamespace(when_idle=3))
    assert built == [1] and restarted == [["systemctl", "--user", "restart", "sha-agent.service"]]

    with open(tmp_path / "install.lock", "w") as held:  # another waiter holds the lock
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        cli.cmd_install(SimpleNamespace(when_idle=3))
    assert "already waiting" in capsys.readouterr().out and built == [1]


def test_sealing_checks_with_the_name_it_sealed_under(tmp_path, monkeypatch):
    """Seen: sealing the profiles key failed its own check, which unsealed it as the data key."""
    from sha_local import cli

    sealed: dict[str, tuple[str, bytes]] = {}

    def run(cmd, input=None, check=False, capture_output=False):
        from types import SimpleNamespace

        name = next(a.split("=", 1)[1] for a in cmd if a.startswith("--name="))
        if cmd[2] == "encrypt":
            (tmp_path / "x.tmp").write_bytes(b"sealed")
            sealed[cmd[-1]] = (name, input)
            return SimpleNamespace(returncode=0, stdout=b"")
        stored_name, data = sealed[cmd[-2]]
        return SimpleNamespace(returncode=0 if stored_name == name else 1, stdout=data if stored_name == name else b"")

    monkeypatch.setattr(cli.shutil, "which", lambda name: "/usr/bin/" + name)
    monkeypatch.setattr(cli, "has_tpm", lambda: False)
    monkeypatch.setattr(cli.subprocess, "run", run)
    password = cli.profiles_password(b"k" * 32).encode()
    assert cli.seal_data_key(password, tmp_path / "x", name="profiles-key") == "host"
    assert cli.unseal(tmp_path / "x.tmp", "profiles-key") == password
