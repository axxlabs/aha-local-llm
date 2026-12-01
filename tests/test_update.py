# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Axxlabs Limited
"""Release updates (SPEC §3.9 `sha update`, §10.2): only a signed, matching release is installed, and a release
that doesn't start is put back, data included."""

from __future__ import annotations

import json
import shutil
import subprocess
import tarfile
from pathlib import Path

import pytest

from sha_local import update

pytestmark = pytest.mark.skipif(not shutil.which("ssh-keygen"), reason="needs OpenSSH's ssh-keygen")


def make_key(tmp: Path, name: str = "key") -> tuple[Path, Path]:
    key = tmp / name
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", update.SIGNER, "-f", str(key)], check=True)
    signers = tmp / f"{name}-signers"
    pub = (tmp / f"{name}.pub").read_text().split()
    signers.write_text(f'{update.SIGNER} namespaces="{update.NAMESPACE}" {pub[0]} {pub[1]}\n')
    return key, signers


def sign(key: Path, manifest: Path) -> None:
    manifest.with_name(manifest.name + ".sig").unlink(missing_ok=True)  # ssh-keygen won't replace one
    subprocess.run(
        ["ssh-keygen", "-q", "-Y", "sign", "-f", str(key), "-n", update.NAMESPACE, str(manifest)], check=True
    )


def make_release(tmp: Path, key: Path, n: int, storage: int = 17, tamper: bool = False) -> update.Latest:
    """A release as `scripts/release.sh` publishes it, served from files."""
    src = tmp / f"src-{n}" / f"sha-local-llm-release-{n}"
    (src / "deploy").mkdir(parents=True)
    (src / "RELEASE").write_text(f"{n} abc{n}\n")
    archive = tmp / f"sha-local-llm-release-{n}.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        tar.add(src, arcname=src.name)
    manifest = tmp / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "release": n,
                "archive": {"name": archive.name, "sha256": update.sha256(archive)},
                "storage": storage,
            }
        )
    )
    sign(key, manifest)
    if tamper:
        archive.write_bytes(archive.read_bytes() + b"x")
    return update.Latest(
        n,
        {
            "manifest.json": manifest.as_uri(),
            "manifest.json.sig": (tmp / "manifest.json.sig").as_uri(),
            archive.name: archive.as_uri(),
        },
    )


def test_the_latest_release_is_read_from_githubs_answer():
    body = {
        "tag_name": "release-4",
        "assets": [{"name": "manifest.json", "browser_download_url": "https://example.invalid/m"}],
    }
    assert update.parse_latest(body) == update.Latest(4, {"manifest.json": "https://example.invalid/m"})
    assert update.parse_latest({"tag_name": "v4"}) is None


def test_only_a_release_signed_by_the_release_key_is_accepted(tmp_path):
    key, signers = make_key(tmp_path)
    other, _ = make_key(tmp_path, "other")
    latest = make_release(tmp_path, key, 2)
    into = tmp_path / "in"
    into.mkdir()
    manifest, archive = update.fetch_release(latest, into, signers)
    assert manifest["release"] == 2 and archive.exists()

    sign(other, tmp_path / "manifest.json")  # signed by someone else
    with pytest.raises(update.UpdateError, match="signature"):
        update.fetch_release(latest, into, signers)


def test_an_archive_that_doesnt_match_the_manifest_is_refused(tmp_path):
    key, signers = make_key(tmp_path)
    latest = make_release(tmp_path, key, 2, tamper=True)
    into = tmp_path / "in"
    into.mkdir()
    with pytest.raises(update.UpdateError, match="doesn't match"):
        update.fetch_release(latest, into, signers)


def rig(tmp_path, monkeypatch, healthy: bool, storage: int):
    """A release-1 install in a fake home, offered release 2."""
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(update.Path, "home", classmethod(lambda cls: home))
    key, signers = make_key(tmp_path)
    one = home / "releases" / "1"
    (one / "deploy").mkdir(parents=True)
    shutil.copy(signers, one / "deploy" / "release-signers")
    (home / "releases" / "current").symlink_to("1")
    monkeypatch.setattr(update, "SOURCE", one)
    monkeypatch.setattr(update, "RELEASE_NUMBER", 1)
    monkeypatch.setattr(update, "prepare", lambda target: None)
    monkeypatch.setattr(update, "state_file", lambda: home / "update.json")
    latest = make_release(tmp_path, key, 2, storage=storage)
    monkeypatch.setattr(update, "fetch_latest", lambda: latest)
    data = home / "data"
    data.mkdir()
    (data / "format.json").write_text(json.dumps({"rest": 1, "version": 17}))
    (data / "memory.json").write_text("before")
    installed: list[str] = []

    def install(release_dir: Path) -> None:
        installed.append(release_dir.name)
        if release_dir.name == "2":  # the new release migrates the data
            (data / "memory.json").write_text("migrated")

    def run():
        return update.run(
            False,
            healthy=lambda s: healthy,
            idle=lambda: True,
            install_and_restart=install,
            stop=lambda: None,
            data=data,
            log=lambda *a: None,
        )

    return home, data, installed, run


def test_a_healthy_release_stays(tmp_path, monkeypatch):
    home, _, installed, run = rig(tmp_path, monkeypatch, healthy=True, storage=18)
    assert run() == 2
    assert installed == ["2"] and (home / "releases" / "current").resolve().name == "2"
    assert (home / "releases" / "2" / "RELEASE").read_text().startswith("2 ")
    assert (home / "backups" / "before-release-2.tar").exists()  # it migrates: a copy first


def test_a_release_that_doesnt_start_is_put_back_with_its_data(tmp_path, monkeypatch):
    home, data, installed, run = rig(tmp_path, monkeypatch, healthy=False, storage=18)
    assert run() == 1
    assert installed == ["2", "1"] and (home / "releases" / "current").resolve().name == "1"
    assert (data / "memory.json").read_text() == "before"  # the migration is undone
    assert "didn't start" in json.loads((home / "update.json").read_text())["error"]


def test_no_copy_when_the_release_doesnt_migrate(tmp_path, monkeypatch):
    home, _, _, run = rig(tmp_path, monkeypatch, healthy=True, storage=17)
    assert run() == 2
    assert not (home / "backups").exists()


def test_a_hot_staging_install_isnt_updated(monkeypatch):
    monkeypatch.setattr(update, "RELEASE_NUMBER", None)
    with pytest.raises(update.UpdateError, match="hot-staging"):
        update.run(False, None, None, None, None, Path("."))


def test_init_writes_the_update_choice(tmp_path):
    import tomllib

    from sha_local import cli
    from sha_local.config import settings_toml

    raw = tomllib.loads(settings_toml(cli.UPDATES["notify"]))
    assert raw["update"] == {"auto": False, "check": True}
    assert tomllib.loads(settings_toml())["update"] == {"auto": True, "check": True}
