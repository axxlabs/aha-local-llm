# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Axxlabs Limited
"""The `sha` command (SPEC §3.9).

Host side: init, install, start/stop, pairing, accounts, memories, export, doctor. They talk to the running
agent through its Unix socket in the data folder. `sha run` is the agent itself (the container's entrypoint).
"""

from __future__ import annotations

import argparse
import fcntl
import getpass
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from .config import DEFAULT_TOML, HOME_CONFIG, HOME_DATA, Config, host_language, language_tag, settings_toml
from .update import ROOT_HELPER

REPO = Path(__file__).resolve().parents[1]
DEPLOY = REPO / "deploy"
QUADLET_DIR = Path.home() / ".config" / "containers" / "systemd"
UNITS = [
    "sha-internal.network",
    "sha-egress.network",
    "sha-llm.container",
    "sha-browser.container",
    "sha-agent.container",
]
SERVICES = ["sha-agent", "sha-browser", "sha-llm"]
BROWSER_IMAGE = "localhost/sha-browser:latest"
# The keys (SPEC §3.8.1): sealed by root in KEY_DIR, published unsealed for this account in KEY_RUN (memory).
ACCOUNT = getpass.getuser()  # a release install's `sha`, or the developer's own login: both can share a computer
KEY_DIR = Path(os.environ.get("SHA_KEY_DIR", "/etc/sha")) / ACCOUNT
KEY_RUN = Path(os.environ.get("SHA_KEY_RUN", "/run/sha")) / ACCOUNT
KEY_HELPER = ROOT_HELPER
PROFILES_KEY_CRED = KEY_DIR / "profiles-key.cred"
PROFILES_ENC = HOME_DATA / "browser-profiles.enc"  # each person's browser profile, encrypted (SPEC §3.4)
AGENT_IMAGE = "localhost/sha-agent:latest"
DATA_KEY_CRED = KEY_DIR / "data-key.cred"
USER_CREDS = HOME_CONFIG.parent  # where installs before release 4 sealed them, with `systemd-creds --user`
MODELS_INI = HOME_CONFIG.parent / "models.ini"  # deploy/models.ini with the presets whose files are here (SPEC §3.2)
# Model files at a fixed revision of their repository, never a moving branch, and checked against these hashes
# after download: the release that names them is signed, so the files are as good as signed too.
QWEN36 = "https://huggingface.co/unsloth/Qwen3.6-35B-A3B-GGUF/resolve/a483e9e6cbd595906af30beda3187c2663a1118c"
QWEN38 = "https://huggingface.co/unsloth/Qwen3.8-27B-GGUF/resolve/4af51b3542f775b0a8e4b310bfb3f17e01c306c9"
FILE_SHA256 = {
    "Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf": "707a55a8a4397ecde44de0c499d3e68c1ad1d240d1da65826b4949d1043f4450",
    "Qwen3.6-35B-A3B-UD-IQ3_XXS.gguf": "9c964e657212fea1f24905dd7b0a89b82fd807d19fab0b41da14251b07b88fbe",
    "Qwen3.6-35B-A3B-mmproj-F16.gguf": "8971ee4f331ff0a4c609374f32984b3d4e6dc086c0aa35f1d637fad1829e887f",
    "Qwen3.8-27B-UD-IQ3_S.gguf": "d847e2c1e4aa276e4b7b8e9ad7628050e61e165d49ab995407bc36677a6f3864",
    "Qwen3.8-27B-mmproj-F16.gguf": "cbb841a9ee0636b2ec172f5bb8df2ea8dfeb01e90fe7c6126581d662a0b4e43e",
}
MODEL_FILES = {  # per model (the ids of MODELS): the model, then its vision projector (SPEC §3.2)
    "qwen3.8-27b": {
        "Qwen3.8-27B-UD-IQ3_S.gguf": f"{QWEN38}/Qwen3.8-27B-UD-IQ3_S.gguf",
        "Qwen3.8-27B-mmproj-F16.gguf": f"{QWEN38}/mmproj-F16.gguf",
    },
    "qwen3.6-35b": {
        "Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf": f"{QWEN36}/Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf",
        "Qwen3.6-35B-A3B-mmproj-F16.gguf": f"{QWEN36}/mmproj-F16.gguf",
    },
    "qwen3.6-35b-8gb": {  # the same model at 3 bits
        "Qwen3.6-35B-A3B-UD-IQ3_XXS.gguf": f"{QWEN36}/Qwen3.6-35B-A3B-UD-IQ3_XXS.gguf",
        "Qwen3.6-35B-A3B-mmproj-F16.gguf": f"{QWEN36}/mmproj-F16.gguf",
    },
}
BROWSER_CONFIG = HOME_CONFIG.parent / "browser.json"  # the browser's Playwright MCP configuration (SPEC §3.7)


def die(message: str) -> None:
    print(message, file=sys.stderr)
    raise SystemExit(1)


def admin(request: dict, timeout: float = 30) -> dict:
    path = HOME_DATA / "agent.sock"
    if not path.exists():
        die("sha isn't running (no agent socket). Start it with `sha start`.")
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(timeout)
        s.connect(str(path))
        s.sendall((json.dumps(request) + "\n").encode())
        buf = b""
        while not buf.endswith(b"\n"):
            chunk = s.recv(65536)
            if not chunk:
                break
            buf += chunk
    reply = json.loads(buf or b"{}")
    if not reply.get("ok"):
        die(f"sha: {reply.get('error', 'no reply')}")
    return reply


def fingerprint(key_b64: str) -> str:
    digest = hashlib.sha256(key_b64.encode()).hexdigest()[:20].upper()
    return " ".join(digest[i : i + 4] for i in range(0, 20, 4))


def fetch_pin(url: str) -> str:
    import httpx

    if url.startswith("unix:"):
        transport = httpx.HTTPTransport(uds=url[5:])
        base = "http://localhost"
    else:
        parts = urlsplit(url)
        transport = httpx.HTTPTransport()
        base = f"{'https' if parts.scheme == 'wss' else 'http'}://{parts.netloc}"
    with httpx.Client(transport=transport, timeout=10) as c:
        r = c.get(f"{base}/.well-known/sha-gateway.json")
        r.raise_for_status()
        return r.json()["gateway"]


# ---- the data key (SPEC §3.8.1): sealed by root through the key helper, never stored in the clear


def seal_data_key(key: bytes, name: str = "data-key") -> str:
    """Seal a key to this computer (host key + TPM, or host key only without a TPM) and publish it for this
    account in KEY_RUN; returns which."""
    if not KEY_HELPER.exists():
        die(f"The key helper isn't installed: run `sudo {DEPLOY / 'setup-key.sh'}`.")
    cmd = [str(KEY_HELPER), "seal", ACCOUNT, name]
    r = subprocess.run(cmd if os.geteuid() == 0 else ["sudo", "-n", *cmd], input=key, capture_output=True)
    if r.returncode != 0:
        die(f"Sealing the {name} failed: {r.stderr.decode(errors='replace').strip()}")
    return r.stdout.decode().strip().splitlines()[-1]


def unseal(name: str) -> bytes | None:
    """The key the helper published for this account (in memory), if it's there."""
    try:
        data = (KEY_RUN / name).read_bytes()
    except OSError:
        return None
    return data or None


def unseal_data_key() -> bytes | None:
    key = unseal("data-key")
    return key if key is not None and len(key) == 32 else None


def move_user_creds() -> None:
    """Installs before release 4 sealed the keys to the user (`systemd-creds --user`, systemd 256+): seal them
    again by root, then delete the old files once the new ones are published."""
    old = USER_CREDS / "data-key.cred"
    if not old.exists() or DATA_KEY_CRED.exists():
        return
    r = subprocess.run(["systemd-creds", "--user", "decrypt", "--name=data-key", str(old), "-"], capture_output=True)
    if r.returncode != 0 or len(r.stdout) != 32:
        die(f"Can't unseal {old} to move it; nothing was changed. `sha restore` with the recovery code seals it anew.")
    key = r.stdout
    with_key = seal_data_key(key, "data-key")
    if unseal_data_key() != key:
        die(f"The data key was sealed again but isn't published in {KEY_RUN}; {old} is kept.")
    ensure_profiles(key, force=True)  # the profiles' key comes from the data key
    for f in ("data-key.cred", "profiles-key.cred"):
        (USER_CREDS / f).unlink(missing_ok=True)
    print(f"Moved the data key to {DATA_KEY_CRED} ({with_key}), sealed by root.")


OWN_TERMINAL = (
    "run `sha recovery-key --show` yourself, in a terminal of your own (not through a coding agent or its `!`), "
    "and write it down or put it in your password manager"
)


def own_terminal() -> bool:
    """Output goes to a terminal the person reads, not into a program's capture: a coding agent doing the setup
    keeps everything a command prints, and sends it to its model."""
    return sys.stdout.isatty()


def show_recovery_code(key: bytes) -> None:
    from .vault import recovery_code

    if not own_terminal():
        print(f"\nThe recovery code for your sha data isn't printed here, where a program reads it: {OWN_TERMINAL}.")
        print("You need it to restore a backup on another computer, or after this computer's TPM is cleared.")
        return
    print("\nRecovery code for your sha data (shown once; `sha recovery-key --show` shows it again):\n")
    print(f"    {recovery_code(key)}\n")
    print("Keep it offline (paper, a password manager). You need it to restore a backup of your data on another")
    print("computer, or after this computer's TPM is cleared. Without it, that data can't be read by anyone.")


def ensure_data_key() -> None:
    move_user_creds()  # an older install's key, before deciding there's none
    if DATA_KEY_CRED.exists():
        return
    key = os.urandom(32)
    with_key = seal_data_key(key, "data-key")
    print(f"Created the data key, sealed to this computer ({with_key}): {DATA_KEY_CRED}")
    if with_key == "host":
        print("No TPM found: this protects copies and backups of the data folder, but not a stolen disk.")
    show_recovery_code(key)


def profiles_password(data_key: bytes) -> str:
    """The browser profiles' gocryptfs password, derived from the data key: its recovery code covers them too."""
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF

    return HKDF(hashes.SHA256(), 32, None, b"sha-browser-profiles-v1").derive(data_key).hex()


def ensure_profiles(data_key: bytes | None = None, force: bool = False) -> None:
    """The key of the encrypted folder for each person's browser profile (SPEC §3.4 "Browser profiles"): derived
    from the data key and sealed to this computer like it. The browser container makes and mounts the folder
    itself (gocryptfs), so the decrypted files never exist on the host."""
    if PROFILES_KEY_CRED.exists() and not force:
        return
    key = data_key or unseal_data_key()
    if key is None:
        die(f"No data key in {KEY_RUN} (`sudo systemctl start sha-key`), so the browser profiles' key can't be made.")
    seal_data_key(profiles_password(key).encode(), "profiles-key")
    PROFILES_ENC.mkdir(mode=0o700, parents=True, exist_ok=True)


def cmd_recovery_key(a) -> None:
    if not a.show:
        die("This prints the key that decrypts all your sha data. Run `sha recovery-key --show` to see it.")
    if not own_terminal():
        die(f"This prints the key that decrypts all your sha data, so only to a terminal: {OWN_TERMINAL}.")
    key = unseal_data_key()
    if key is None:
        die(f"No data key in {KEY_RUN}: is sha-key.service running (`sudo systemctl start sha-key`)?")
    from .vault import recovery_code

    print(recovery_code(key))


def cmd_restore(a) -> None:
    """Seal a recovery code (read from stdin, never from the command line) to this computer."""
    from .vault import parse_recovery_code

    if DATA_KEY_CRED.exists() and unseal_data_key() is not None and not a.force:
        die(
            f"{DATA_KEY_CRED} already holds a working key; replacing it with --force makes the current data unreadable."
        )
    if sys.stdin.isatty():
        print("Type or paste the recovery code, then Enter:", file=sys.stderr)
    try:
        key = parse_recovery_code(sys.stdin.readline())
    except ValueError as e:
        die(str(e))
    with_key = seal_data_key(key, "data-key")
    if PROFILES_KEY_CRED.exists() or PROFILES_ENC.exists():  # the profiles' key comes from the data key: here too
        ensure_profiles(key, force=True)
    print(f"Sealed the recovery key to this computer ({with_key}). Start sha with `sha restart`.")


def existing(path: Path) -> Path:
    """The path, or its nearest folder that exists."""
    while not path.exists() and path != path.parent:
        path = path.parent
    return path


def disk_encrypted(path: Path) -> bool:
    """Whether a file, folder or block device (/dev/…) sits on dm-crypt."""
    if str(path).startswith("/dev/"):
        device = str(path)
    else:
        src = subprocess.run(
            ["findmnt", "-n", "-o", "SOURCE", "--target", str(existing(path))], capture_output=True, text=True
        )
        device = src.stdout.strip().split("[", 1)[0]
    if not device:
        return False
    tree = subprocess.run(["lsblk", "-n", "-s", "-o", "TYPE", device], capture_output=True, text=True)
    return "crypt" in tree.stdout.split()


HOST = Path("/")  # where /proc, /sys and /etc are read from (tests point it elsewhere)
COREDUMP_DIRS = {"external": "/var/lib/systemd/coredump", "journal": "/var/log/journal"}


def read_host(path: str) -> str:
    try:
        return (HOST / path.lstrip("/")).read_text()
    except OSError:
        return ""


def coredump_storage() -> str:
    """systemd-coredump's Storage= (its default: external), the last setting of its config files winning."""
    storage = "external"
    names = ["usr/lib/systemd/coredump.conf", "etc/systemd/coredump.conf"]
    drop_ins = {}
    for d in ("usr/lib", "etc", "run"):
        for f in sorted((HOST / d / "systemd" / "coredump.conf.d").glob("*.conf")):
            drop_ins[f.name] = str(f.relative_to(HOST))
    for name in names + [drop_ins[k] for k in sorted(drop_ins)]:
        for line in read_host(name).splitlines():
            if m := re.match(r"\s*Storage\s*=\s*(\w+)", line):
                storage = m.group(1).lower()
    return storage


def exposure_warnings(data: Path) -> list[tuple[str, str]]:
    """Where memory or data can reach a disk unencrypted (SPEC §3.8.1): label, what to do. Warnings, never
    failures."""
    out: list[tuple[str, str]] = []
    for line in read_host("/proc/swaps").splitlines()[1:]:
        name = line.split()[0].replace("\\040", " ") if line.split() else ""
        if name and not name.startswith("/dev/zram") and not disk_encrypted(Path(name)):
            out.append((f"swap {name} isn't encrypted", "memory swapped out stays on disk; use zram or encrypted swap"))
    sleep = read_host("/sys/power/disk").strip()
    resume = re.search(r"(^|\s)resume=", read_host("/proc/cmdline"))
    if (sleep and sleep != "[disabled]") or resume:
        out.append(("hibernation is possible", "it writes memory to disk; disable it, or encrypt swap"))
    pattern = read_host("/proc/sys/kernel/core_pattern").strip()
    where = None
    if pattern.startswith("|"):
        if "systemd-coredump" in pattern:
            where = COREDUMP_DIRS.get(coredump_storage())
    elif pattern:
        where = str(Path(pattern).parent) if pattern.startswith("/") else str(data)
    if where and not disk_encrypted(Path(where)):
        out.append(
            (
                f"core dumps are kept unencrypted in {where}",
                "a crash writes memory there; Storage=none in coredump.conf",
            )
        )
    if not disk_encrypted(data):
        out.append(
            (
                "data folder isn't on an encrypted disk",
                "sha encrypts its own files, not model files or freed SSD blocks; full-disk encryption (LUKS) does",
            )
        )
    return out


def print_warnings(warnings: list[tuple[str, str]]) -> None:
    for label, hint in warnings:
        print(f"warn {label}\n     {hint}")


# ---- commands


UPDATES = {  # `sha init --updates` (SPEC §3.9): what the daily timer does on a release install
    "auto": {"update.auto": True, "update.check": True},
    "notify": {"update.auto": False, "update.check": True},
    "off": {"update.auto": False, "update.check": False},
}


def cmd_init(a) -> None:
    if HOME_CONFIG.exists() and not a.force:
        die(f"{HOME_CONFIG} already exists (use --force to replace it).")
    model = a.model or pick_model(*machine()) or TIERS[0]
    pin = a.pin or fetch_pin(a.gateway)
    print(f"Gateway key fingerprint: {fingerprint(pin)}")
    print("Check it matches the one your gateway operator publishes. It's pinned now; sha refuses any other key.")
    HOME_CONFIG.parent.mkdir(parents=True, exist_ok=True)
    HOME_CONFIG.write_text(
        DEFAULT_TOML.format(
            gateway_url=a.gateway,
            pin=pin,
            app_url=a.app,
            name=a.name,
            timezone=a.timezone,
            language=language_tag(a.language) if a.language else host_language(),
            models_dir=Path(a.models).expanduser(),
            device=a.device,
            model=model,
            settings=settings_toml(UPDATES[a.updates]),
        )
    )
    HOME_CONFIG.chmod(0o600)
    from .migrations import start

    start(HOME_DATA)  # born at today's storage version (SPEC §3.8.3)
    HOME_DATA.chmod(0o700)
    print(f"Wrote {HOME_CONFIG} (model {model}).")
    ensure_data_key()
    print("Next: `sha install`.")


def render_units(config: Config) -> dict[str, str]:
    from . import BUILD, RELEASE_NUMBER

    gateway_volume = ""
    if config.gateway_url.startswith("unix:"):
        # Mount the socket's folder, not the socket: a restarted gateway makes a new socket file.
        folder = str(Path(config.gateway_url[5:]).parent)
        gateway_volume = f"Volume={folder}:{folder}"
    values = {
        "@DATA@": str(HOME_DATA),
        "@CONFIG@": str(HOME_CONFIG),
        "@MODELS@": str(config.models_dir),
        "@DEPLOY@": str(DEPLOY),
        "@GATEWAY_VOLUME@": gateway_volume,
        "@AGENT_IMAGE@": AGENT_IMAGE,
        "@KEY_RUN@": str(KEY_RUN),
        "@BROWSER_CONFIG@": str(BROWSER_CONFIG),
        "@MODELS_INI@": str(MODELS_INI),
        "@BROWSER_IMAGE@": BROWSER_IMAGE,
        "@PROFILES_ENC@": str(PROFILES_ENC),
        "@TIMEZONE@": config.timezone,
        "@LANG@": config.language.replace("-", "_") + ".UTF-8",
        "@GPU@": "AddDevice=nvidia.com/gpu=all" if config.models_device == "gpu" else "# no GPU: [models] device = cpu",
        "@CPU_ARGS@": "" if config.models_device == "gpu" else " --n-gpu-layers 0",
        "@BUILD@": BUILD,
        "@RELEASE@": "" if RELEASE_NUMBER is None else str(RELEASE_NUMBER),
    }
    out = {}
    for unit in UNITS:
        text = (DEPLOY / "quadlet" / unit).read_text()
        for k, v in values.items():
            text = text.replace(k, v)
        out[unit] = text
    return out


def render_models_ini(config: Config) -> str:
    """deploy/models.ini without the presets whose files aren't on this computer (SPEC §3.2): the model server
    lists what it's given, and the app offers only what the server lists."""
    blocks: list[list[str]] = [[]]
    for line in (DEPLOY / "models.ini").read_text().splitlines():
        if re.match(r"\[.+\]\s*$", line):
            comments: list[str] = []  # the ";" lines just above a section belong to it
            while blocks[-1] and blocks[-1][-1].startswith(";"):
                comments.insert(0, blocks[-1].pop())
            blocks.append(comments)
        blocks[-1].append(line)

    def name(block: list[str]) -> str:
        return next((x for x in block if x.startswith("[")), "[*]").strip()[1:-1]

    def files(block: list[str]) -> tuple[str, ...]:
        return tuple(Path(x.split("=", 1)[1].strip()).name for x in block if re.match(r"(model|mmproj)\s*=", x))

    # The household's preset and those this machine's card and RAM allow (on the CPU, its RAM), never one for a
    # bigger machine. The household's loads on start.
    vram, ram = machine()

    def here(block: list[str]) -> bool:
        if name(block) == "*":
            return True
        card_ok, ram_ok = fits(name(block), vram, ram)
        allowed = name(block) == config.llm_model or (ram_ok and (card_ok or config.models_device == "cpu"))
        return allowed and all((config.models_dir / f).exists() for f in files(block))

    for b in blocks:
        if name(b) == config.llm_model:
            b.insert(b.index(f"[{name(b)}]") + 1, "load-on-startup = true")
    return "\n".join("\n".join(b) for b in blocks if here(b)).rstrip("\n") + "\n"


def render_browser_config(config: Config) -> str:
    """The browser's configuration: launch arguments, the household's language and timezone (SPEC §3.4)."""
    text = (DEPLOY / "browser" / "config.json").read_text()
    text = text.replace("@LANGUAGE@", config.language).replace("@TIMEZONE@", config.timezone)
    json.loads(text)  # a broken template must fail here, not in the browser
    return text


IDLE_POLL = 15  # seconds between looks at the agent while waiting to install
IDLE_SECONDS = 30  # quiet before a deploy restarts the agent (2026-12-04, the owner: 3 minutes was too long)


def idle_now(quiet_seconds: int) -> bool:
    """Nobody's task is running, no topic is checking on its own, no card waits for anyone, and nothing happened
    for `quiet_seconds`. (2026-11-30: a restart cut a topic's check off two seconds before it reported: checks run
    exactly when the household is idle, so idle alone isn't enough.)"""
    st = admin({"cmd": "status"})
    # An agent from before these fields: only whether a task runs is known.
    busy = st["running"] or st.get("checks", 0) or st.get("cards", 0)
    return not busy and st.get("idle", quiet_seconds) >= quiet_seconds


def cmd_install(a) -> None:
    if not getattr(a, "when_idle", None):
        install()
        return
    # One waiter at a time: it builds when it installs, so it always installs the latest code (seen: two waiters
    # queued minutes apart, the older one restarting the agent again later for nothing).
    lock = open(HOME_DATA / "install.lock", "w")  # noqa: SIM115 (held until the process ends)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("Another `sha install --when-idle` is already waiting; it will install the latest code.")
        return
    quiet = int(a.when_idle * 60)
    print(f"Waiting until nobody has used sha for {a.when_idle:g} minutes and no card waits…", flush=True)
    while True:
        while not idle_now(quiet):
            time.sleep(IDLE_POLL)
        install()
        if idle_now(quiet):  # still nobody: restart now
            break
        print("Someone started using sha while it was building; waiting again.", flush=True)
    subprocess.run(["systemctl", "--user", "restart", "sha-agent.service"], check=True)
    print("Restarted the agent with the new build.")


def install() -> None:
    config = Config.load(HOME_CONFIG)
    missing = [f for f in model_files(config) if not f.exists()]
    if missing:
        die(f"Model not found: {missing[0]}\nDownload the model and its vision file with:\n  sha models download")
    if not shutil.which("podman"):
        die("Podman is needed: sudo dnf install podman")
    print("Building the agent image…")
    subprocess.run(
        ["podman", "build", "-q", "-t", AGENT_IMAGE, "-f", str(DEPLOY / "Containerfile"), str(REPO)], check=True
    )
    QUADLET_DIR.mkdir(parents=True, exist_ok=True)
    print("Building the browser image…")
    subprocess.run(
        ["podman", "build", "-q", "-t", BROWSER_IMAGE, "-f", str(DEPLOY / "browser" / "Containerfile"), str(DEPLOY)],
        check=True,
    )
    move_user_creds()
    ensure_profiles()  # each person's browser profile, encrypted (SPEC §3.4 "Browser profiles")
    for name, text in render_units(config).items():
        (QUADLET_DIR / name).write_text(text)
    BROWSER_CONFIG.write_text(render_browser_config(config))
    MODELS_INI.write_text(render_models_ini(config))
    install_update_timer()
    subprocess.run(["systemctl", "--user", "daemon-reload"], check=True)
    print(f"Installed {len(UNITS)} units in {QUADLET_DIR}. Start with `sha start`.")
    print("To keep sha running when you're logged out: loginctl enable-linger $USER")
    if UPDATE_TIMER.exists():
        subprocess.run(["systemctl", "--user", "enable", "--now", "sha-update.timer"], check=False)


USER_UNITS = Path.home() / ".config" / "systemd" / "user"
UPDATE_TIMER = USER_UNITS / "sha-update.timer"
UPDATE_SERVICE = """\
[Unit]
Description=sha: check for and install a new release (SPEC §3.9)
After=network-online.target

[Service]
Type=oneshot
ExecStart=%h/releases/current/.venv/bin/sha update --timer
"""
UPDATE_TIMER_UNIT = """\
[Unit]
Description=sha: look for a new release once an hour

[Timer]
OnBootSec=15min
OnUnitActiveSec=1h
RandomizedDelaySec=10min
Persistent=true

[Install]
WantedBy=timers.target
"""


def install_update_timer() -> None:
    """Release installs only (SPEC §3.9): a hot-staging checkout is updated by its developer."""
    from . import RELEASE_NUMBER

    if RELEASE_NUMBER is None:
        return
    USER_UNITS.mkdir(parents=True, exist_ok=True)
    (USER_UNITS / "sha-update.service").write_text(UPDATE_SERVICE)
    UPDATE_TIMER.write_text(UPDATE_TIMER_UNIT)


def cmd_uninstall(a) -> None:
    subprocess.run(["systemctl", "--user", "stop", *[f"{s}.service" for s in SERVICES]], check=False)
    for unit in UNITS:
        (QUADLET_DIR / unit).unlink(missing_ok=True)
    subprocess.run(["systemctl", "--user", "daemon-reload"], check=False)
    print(f"Removed the units. Your data stays in {HOME_DATA}.")


def systemctl(action: str) -> None:
    subprocess.run(["systemctl", "--user", action, *[f"{s}.service" for s in SERVICES]], check=True)


def cmd_status(a) -> None:
    for s in reversed(SERVICES):
        state = subprocess.run(
            ["systemctl", "--user", "is-active", f"{s}.service"], capture_output=True, text=True
        ).stdout.strip()
        print(f"{s:12} {state}")
    if (HOME_DATA / "agent.sock").exists():
        st = admin({"cmd": "status"})
        print(
            f"\ngateway  {st['gateway']}\ntunnel   {st['tunnel']}\naccounts {st['accounts']}"
            f"\ndevices  {st['devices']} ({st['online']} online)"
            f"\ntools    {st['tools']}\nrunning  {st['running']} task(s)\nversion  {st['version']}"
            f"\ncomputer {st.get('fingerprint', '?')}  (fingerprint: compare with the app's Settings)"
        )
        if cache := st.get("cache"):  # the model server's cache hits since the agent started (SPEC §3.2)
            order = ["request first", "request step", "wake first", "wake step", "title"]
            got = [(k, v) for k in order if (v := cache.get(k))]
            parts = [f"{k} {v['rate']}% {v.get('read_ms', 0) / 1000:.1f}s ({v['calls']})" for k, v in got]
            print("cache    " + " · ".join(parts) + "  (cached share, average prompt reading time, calls; since start)")
    from .update import status_line

    if line := status_line():
        print(line)


def cmd_logs(a) -> None:
    os.execvp("journalctl", ["journalctl", "--user", "-u", f"sha-{a.service}.service", "-n", "100", "-f"])


def print_qr(link: str) -> None:
    import qrcode

    qr = qrcode.QRCode(border=2, error_correction=qrcode.constants.ERROR_CORRECT_L)
    qr.add_data(link)
    qr.make(fit=True)
    qr.print_ascii(invert=True)


def cmd_pair(a) -> None:
    reply = admin({"cmd": "pair", "name": a.name})
    print(f"\n  Scan this with {a.name}'s phone (or open the link on their device) to pair it:\n")
    if not a.no_qr:
        print_qr(reply["link"])
    print(f"\n  {reply['link']}\n\n  Valid for 10 minutes, for one device. Keep it private: it is the pairing key.\n")
    try:
        name = admin({"cmd": "wait_paired", "code": reply["code"], "timeout": 600}, timeout=610)["name"]
        print(f"Paired a device for {name}.")
    except (TimeoutError, OSError, SystemExit):
        print("No device paired; the link expires 10 minutes after it was made.")


def cmd_accounts(a) -> None:
    accounts = admin({"cmd": "accounts"})["accounts"]
    if not accounts:
        print("No accounts yet. Pair someone's phone with `sha pair <name>`.")
    for x in accounts:
        print(f"{x['id'][:8]}  {x['name'] or '-':20} {x['devices']} device(s)  {x['memories']} memories")


def cmd_devices(a) -> None:
    import time as _t

    for d in admin({"cmd": "devices", "account": a.account})["devices"]:
        seen = _t.strftime("%Y-%m-%d %H:%M", _t.localtime(d["last_seen"])) if d["last_seen"] else "never"
        state = "online" if d["online"] else "offline"
        print(f"{d['id'][:10]}  {d['name']:24} {state:8} last seen {seen}{'  push' if d['push'] else ''}")


def cmd_revoke(a) -> None:
    admin({"cmd": "revoke", "account": a.account, "device": a.device})
    print("Revoked: that device can no longer talk to sha. Its keys on this computer are deleted.")


def cmd_rename(a) -> None:
    admin({"cmd": "rename", "account": a.account, "name": a.name})


# ---- mail (SPEC §3.4 "Email")


# What a sign-in that didn't connect says (tools/google_connect.py); the app has its own words.
SIGN_IN_ERRORS = {
    "no_client": "No Google OAuth client yet: run `sha mail setup --client <file>` first.",
    "denied": "Google's page was cancelled. Nothing was saved.",
    "state": "That isn't the address Google sent you back to (no code, or from another sign-in).",
    "refused": "Google refused the sign-in. Try `sha mail connect` again.",
    "no_scopes": "No permission was given on Google's page (every box was left unticked). Nothing was saved.",
    "no_refresh": "Google didn't return a long-lived token. Remove the app at https://myaccount.google.com/permissions "
    "and connect again.",
}


def google_sign_in(client: dict, services: list[str], login_hint: str = ""):
    """`sha mail connect`: the shared sign-in (tools/google_connect.py), caught on the loopback or pasted back."""
    import asyncio
    import select
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    from .tools import google_connect

    caught: list[str] = []

    class Catch(BaseHTTPRequestHandler):
        def do_GET(self):
            caught.append(self.path)
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"Done. You can close this tab and go back to the terminal.")

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Catch)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        flow = google_connect.begin(client, services, server.server_port, login_hint)
        print("Open this link and sign in with the Google account to connect:\n")
        print(f"  {flow.url}\n")
        print("On this computer, the page says Done when it's finished. On another device the last page won't load:")
        print("copy its address (it starts with http://127.0.0.1) and paste it here, then Enter.")
        watch = [sys.stdin]
        while not caught:
            ready, _, _ = select.select(watch, [], [], 0.5)
            if ready:
                line = sys.stdin.readline()
                if not line:
                    watch = []  # no terminal (stdin closed): wait for the browser alone
                elif line.strip():
                    caught.append(line.strip())
        return asyncio.run(google_connect.finish(flow, google_connect.code_from(flow, caught[0])))
    except google_connect.SignInError as e:
        die(SIGN_IN_ERRORS.get(e.code, e.code))
    finally:
        server.shutdown()


def cmd_mail(a) -> None:

    if a.action == "setup":
        if not a.client:
            die("Give the OAuth client file you downloaded from Google Cloud: sha mail setup --client <file>")
        raw = json.loads(Path(a.client).expanduser().read_text())
        info = raw.get("installed") or {}
        if not info:
            die('That file isn\'t a Desktop app client (it has no "installed" section). See `sha mail --help`.')
        admin(
            {
                "cmd": "mail_setup",
                "client_id": info.get("client_id", ""),
                "client_secret": info.get("client_secret", ""),
            }
        )
        print("Saved the Google OAuth client (encrypted on this computer). You can delete the downloaded file.")
        print("Next: each person taps Connect in the app (Settings → Connections), or: sha mail connect <person>")
        return
    if a.action == "status":
        for row in admin({"cmd": "mail_status"})["accounts"]:
            conns = row.get("connections") or []
            shown = "; ".join(f"{c['email']} ({', '.join(c['services']) or 'nothing'})" for c in conns)
            print(f"{row['name']:<20} {shown or '(not connected)'}")
        return
    if not a.account:
        die(f"Whose mail? sha mail {a.action} <person>")
    if a.action == "disconnect":
        reply = admin({"cmd": "mail_disconnect", "account": a.account, "email": a.email or ""})
        print(
            "Disconnected."
            + (
                ""
                if reply.get("revoked")
                else " (Google didn't confirm the revocation; "
                "remove access at https://myaccount.google.com/permissions to be sure.)"
            )
        )
        return
    from .tools import google

    chosen = [x.strip().lower() for x in (a.services or "gmail,calendar,drive").split(",") if x.strip()]
    if not chosen or any(x not in google.SERVICES for x in chosen):
        die(f"--services is a comma-separated choice of: {', '.join(google.SERVICES)}")
    signed = google_sign_in(admin({"cmd": "mail_client"}), chosen, a.email or "")
    email, granted = signed.email, signed.scopes
    done = admin(
        {
            "cmd": "mail_connect",
            "account": a.account,
            "email": email,
            "refresh_token": signed.refresh_token,
            "scopes": granted,
        }
    )
    if len(done.get("emails") or []) > 1:
        print(f"{a.account} now has {len(done['emails'])} accounts connected: {', '.join(done['emails'])}.")
    given = [google.SCOPE_WORDS[s] for s in google.SCOPES if s in granted]
    missing = [google.SCOPE_WORDS[s] for s in google.SCOPES if s not in granted]
    print(f"Connected {email} for {a.account}. sha may: {'; '.join(given)}.")
    if missing:
        print(f"Not given: {'; '.join(missing)}. sha says so if asked for one; connect again to add it.")
    print("Every email sent, event changed or file written still needs their approval, each time.")


def cmd_memory(a) -> None:
    if a.action == "list":
        for m in admin({"cmd": "memory_list", "account": a.account})["memories"]:
            print(f"[{m['id']}] {m['text']}  ({m['updated']})")
    elif a.action == "import":
        items = json.loads(Path(a.file).read_text())
        n = admin({"cmd": "memory_import", "account": a.account, "memories": items})["added"]
        print(f"Imported {n} memories.")
    elif a.action == "export":
        print(json.dumps(admin({"cmd": "memory_list", "account": a.account})["memories"], indent=1, ensure_ascii=False))


def cmd_export(a) -> None:
    name = admin({"cmd": "export", "account": a.account})["file"]
    print(f"Exported to {HOME_DATA / 'exports' / name}")


def cmd_delete(a) -> None:
    if (
        not a.yes
        and input(f"Delete everything sha keeps for {a.account}, and unpair its devices? Type 'delete': ") != "delete"
    ):
        die("Not deleted.")
    admin({"cmd": "delete", "account": a.account})
    print("Deleted.")


def services_healthy(seconds: int) -> bool:
    """Every service active and the tunnel connected within `seconds` (SPEC §3.9 step 6)."""
    deadline = time.time() + seconds
    while time.time() < deadline:
        active = all(
            subprocess.run(["systemctl", "--user", "is-active", "-q", f"{s}.service"]).returncode == 0 for s in SERVICES
        )
        if active and (HOME_DATA / "agent.sock").exists():
            try:
                if admin({"cmd": "status"}, timeout=10)["tunnel"].startswith("connected"):
                    return True
            except (OSError, SystemExit, ValueError, KeyError):
                pass
        time.sleep(10)
    return False


def install_release(release_dir: Path) -> None:
    subprocess.run([str(release_dir / ".venv" / "bin" / "sha"), "install"], check=True)
    systemctl("restart")


def cmd_update(a) -> None:
    from . import update

    config = Config.load(HOME_CONFIG) if HOME_CONFIG.exists() else None
    if a.timer and config is not None and not config.update_check:
        return
    check_only = a.check or (a.timer and config is not None and not config.update_auto)
    try:
        update.run(
            check_only,
            healthy=services_healthy,
            idle=lambda: not (HOME_DATA / "agent.sock").exists() or idle_now(IDLE_SECONDS),
            install_and_restart=install_release,
            stop=lambda: systemctl("stop"),
            data=HOME_DATA,
        )
    except update.UpdateError as e:
        if a.timer:
            update.write_state(error=str(e))
        die(f"sha update: {e}")


@dataclass(frozen=True)
class Needs:
    vram: int  # GB of graphics memory
    ram: int  # GB of RAM
    disk: int  # GB free for its files


# The least each model needs of the machine (SPEC §3.2, §3.9 `sha preflight`); `--fit` uses a bigger card. Worked
# out from the files' sizes: RAM holds the experts that don't fit on the card, the prompt cache and ~4 GB for the
# system, the browser and the agent.
MODEL_NEEDS = {
    "qwen3.8-27b": Needs(16, 16, 15),  # all on the card; RAM for the 8 GB prompt cache
    "qwen3.6-35b": Needs(12, 16, 30),  # on 12 GB: ~16 GB of experts mapped from the file; runs on 12 GB + 16 GB
    "qwen3.6-35b-8gb": Needs(8, 16, 16),  # on 8 GB: ~9 GB of experts + 1 GB prompt cache in RAM
}
TIERS = tuple(MODEL_NEEDS)  # what preflight and init pick: the first that fits, best first


def machine() -> tuple[int, int]:
    """This computer's graphics memory (MiB, the biggest card; 0 without nvidia-smi) and RAM (whole GiB)."""
    vram = 0
    if shutil.which("nvidia-smi"):
        q = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"], capture_output=True, text=True
        )
        vram = max((int(x) for x in q.stdout.split() if x.isdigit()), default=0)
    ram = 0
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemTotal:"):
                ram = int(line.split()[1]) // (1024 * 1024)
    except OSError:
        pass
    return vram, ram


def fits(model: str, vram: int, ram: int) -> tuple[bool, bool]:
    """Whether the card and the RAM are big enough for the model. A card reports a little under its size, and RAM
    up to 2 GB under (firmware, an integrated GPU)."""
    need = MODEL_NEEDS[model]
    return vram >= (need.vram - 1) * 1024, ram >= need.ram - 2


def pick_model(vram: int, ram: int) -> str | None:
    """The best preset this machine runs (TIERS), or None."""
    return next((m for m in TIERS if all(fits(m, vram, ram))), None)


def usable_by_all(path: str) -> bool:
    """Whether any user can run the file: it is readable and executable by others, and every folder above it
    can be entered by others."""
    try:
        if os.stat(path).st_mode & 0o005 != 0o005:
            return False
        parent = os.path.dirname(path)
        while True:
            if not os.stat(parent).st_mode & 0o001:
                return False
            if parent == os.path.dirname(parent):
                return True
            parent = os.path.dirname(parent)
    except OSError:
        return False


def preflight_checks(models: Path, model: str | None = None) -> list[tuple[str, bool, str]]:
    """What the machine needs before sha is installed (SPEC §3.9 `sha preflight`): label, ok, how to fix. Without
    a model, the best one the machine runs."""
    out: list[tuple[str, bool, str]] = []
    out.append(("systemd-creds", bool(shutil.which("systemd-creds")), "a Linux with systemd 255 or later"))
    rootless = (
        subprocess.run(["podman", "info", "--format", "{{.Host.Security.Rootless}}"], capture_output=True, text=True)
        if shutil.which("podman")
        else None
    )
    out.append(
        (
            "rootless Podman",
            bool(rootless and rootless.stdout.strip() == "true"),
            "sudo dnf install podman  (Debian/Ubuntu: sudo apt install podman)",
        )
    )
    vram, ram = machine()
    picked = model or pick_model(vram, ram)
    smallest = MODEL_NEEDS[TIERS[-1]]
    out.append(
        (
            f"model {picked}" if picked else "a model that fits",
            picked is not None,
            f"at least an NVIDIA GPU with {smallest.vram} GB and {smallest.ram} GB of RAM",
        )
    )
    model = picked or TIERS[-1]
    need = MODEL_NEEDS[model]
    card_ok, ram_ok = fits(model, vram, ram)
    out.append(
        (
            f"NVIDIA GPU with {need.vram} GB, found {round(vram / 1024)} GB",
            card_ok,
            f"an NVIDIA GPU with {need.vram} GB of memory and its driver (nvidia-smi)",
        )
    )
    cdi = (
        subprocess.run(["nvidia-ctk", "cdi", "list"], capture_output=True, text=True)
        if shutil.which("nvidia-ctk")
        else None
    )
    out.append(
        (
            "GPU for containers (CDI)",
            bool(cdi and "nvidia.com/gpu=all" in cdi.stdout),
            "install the NVIDIA Container Toolkit, then sudo nvidia-ctk cdi generate --output=/etc/cdi/nvidia.yaml",
        )
    )
    out.append((f"{need.ram} GB of RAM, found {ram} GB", ram_ok, f"a computer with {need.ram} GB of RAM"))
    where = existing(models)
    free = shutil.disk_usage(where).free // 1024**3
    out.append(
        (
            f"{need.disk} GB free for the models in {where}, found {free} GB",
            free >= need.disk,
            "free some space, or --models",
        )
    )
    uv = shutil.which("uv")
    uv = os.path.realpath(uv) if uv else ""
    out.append(
        (
            "uv, installed for all users (sha runs as its own user)",
            bool(uv) and usable_by_all(uv),
            f"found {uv or 'none'}; Fedora: sudo dnf install uv, elsewhere UV_INSTALL_DIR=/usr/local/bin with the "
            "installer from https://docs.astral.sh/uv/",
        )
    )
    for tool, fix in (
        ("ssh-keygen", "sudo dnf install openssh  (checks the release signature)"),
        ("setfacl", "sudo dnf install acl  (shares folders with sha)"),
        ("git", "sudo dnf install git"),
        ("curl", "sudo dnf install curl"),
    ):
        out.append((tool, bool(shutil.which(tool)), fix))
    return out


def cmd_preflight(a) -> None:
    checks = preflight_checks(Path(a.models).expanduser(), a.model)
    for label, ok, fix in checks:
        print(f"{'ok  ' if ok else 'FAIL'} {label}" + (f"\n     {fix}" if not ok else ""))
    tpm = subprocess.run(["systemd-analyze", "has-tpm2", "-q"], capture_output=True).returncode == 0
    hint = "" if tpm else "\n     without one, the data key is sealed to the disk only"
    print(f"{'ok  ' if tpm else 'warn'} TPM{hint}")
    print_warnings(exposure_warnings(HOME_DATA))
    raise SystemExit(0 if all(ok for _, ok, _ in checks) else 1)


def cmd_doctor(a) -> None:
    checks = []

    def check(label: str, ok: bool, hint: str = "") -> None:
        checks.append(ok)
        print(f"{'ok  ' if ok else 'FAIL'} {label}" + (f"\n     {hint}" if hint and not ok else ""))

    check("config", HOME_CONFIG.exists(), "run `sha init`")
    if not HOME_CONFIG.exists():
        raise SystemExit(1)
    config = Config.load(HOME_CONFIG)
    check("podman", bool(shutil.which("podman")), "sudo dnf install podman  (Debian/Ubuntu: sudo apt install podman)")
    check("key helper installed", KEY_HELPER.exists(), f"sudo {DEPLOY / 'setup-key.sh'}")
    check("git and curl", bool(shutil.which("git") and shutil.which("curl")), "sudo dnf install git curl")
    cdi = (
        subprocess.run(["nvidia-ctk", "cdi", "list"], capture_output=True, text=True)
        if shutil.which("nvidia-ctk")
        else None
    )
    if config.models_device == "gpu":
        check(
            "NVIDIA GPU for containers (CDI)",
            bool(cdi and "nvidia.com/gpu=all" in cdi.stdout),
            "sudo nvidia-ctk cdi generate --output=/etc/cdi/nvidia.yaml",
        )
    else:
        print("ok   the model runs on the CPU ([models] device = cpu): slower replies")
    model, vision = model_files(config)
    check(f"model {model.name}", file_ok(model), "sha models download (missing, or not the file this release names)")
    check("vision file", file_ok(vision), "sha models download (missing, or not the file this release names)")
    check("units installed", all((QUADLET_DIR / u).exists() for u in UNITS), "sha install")
    installed = BROWSER_CONFIG.read_text() if BROWSER_CONFIG.exists() else ""
    check(
        "browser configuration up to date",
        installed == render_browser_config(config),
        "sha install, then sha restart (it has the household's language and timezone, SPEC §3.4)",
    )
    check(
        "model presets up to date",
        MODELS_INI.exists() and MODELS_INI.read_text() == render_models_ini(config),
        "sha install, then sha restart (the model server offers the models whose files are here, SPEC §3.2)",
    )
    check(
        "data key sealed to this computer",
        DATA_KEY_CRED.exists() and unseal_data_key() is not None,
        "sha install creates it; `sudo systemctl status sha-key` says why it isn't unsealed; after a TPM reset or a"
        " move, `sha restore` with your recovery code",
    )
    print_warnings(exposure_warnings(HOME_DATA))
    if (HOME_DATA / "agent.sock").exists():
        st = admin({"cmd": "status"})
        check(
            f"agent running, tunnel {st['tunnel']}",
            st["tunnel"].startswith("connected"),
            "check the gateway address in the config and `sha logs agent`",
        )
    raise SystemExit(0 if all(checks) else 1)


def model_files(config: Config, model: str | None = None) -> dict[Path, str]:
    """Where each file of a model (the default one, unless named) is kept on this computer → its address."""
    model = model or config.llm_model
    if model not in MODEL_FILES:
        die(f"No model {model!r} ([models] model in the config). The models: {', '.join(MODEL_FILES)}.")
    return {config.models_dir / name: url for name, url in MODEL_FILES[model].items()}


def file_ok(path: Path) -> bool:
    """The file is the one this release names (FILE_SHA256). Hashing 23 GB takes a minute, so a stamp beside it
    remembers a file already checked, by its size and change time."""
    want = FILE_SHA256[path.name]
    if not path.exists():
        return False
    st = path.stat()
    mark = f"{want} {st.st_size} {st.st_mtime_ns}"
    stamp = path.with_name(path.name + ".sha256")
    if stamp.exists() and stamp.read_text().strip() == mark:
        return True
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1 << 24):
            h.update(chunk)
    if h.hexdigest() != want:
        return False
    stamp.write_text(mark + "\n")
    return True


def cmd_models(a) -> None:
    config = Config.load(HOME_CONFIG)
    model = a.model or config.llm_model
    config.models_dir.mkdir(parents=True, exist_ok=True)
    for target, url in model_files(config, model).items():
        if target.exists():
            print(f"checking {target.name}…", flush=True)
            if file_ok(target):
                print(f"have {target.name}")
                continue
            die(f"{target} isn't the file this release names (its SHA-256 differs). Delete it and run this again.")
        print(f"downloading {target.name}…")
        part = target.with_name(target.name + ".part")
        subprocess.run(["curl", "-fL", "-C", "-", "-o", str(part), url], check=True)
        part.rename(target)
        if not file_ok(target):
            target.unlink()
            die(f"{target.name} downloaded, but it isn't the file this release names (its SHA-256 differs); deleted.")
    if model != config.llm_model or not MODELS_INI.exists() or MODELS_INI.read_text() != render_models_ini(config):
        print("Then `sha install` and `sha restart`: the model server offers it after that.")


def cmd_run(a) -> None:
    from .service import main

    main()


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="sha", description="sha, a self-hosted assistant, on your own computer.")
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("init", help="create the configuration and pin the gateway's key")
    s.add_argument("--gateway", default="wss://gateway.sha.axxlabs.ai/v1/tunnel")
    s.add_argument("--pin", help="the gateway's public key, if you have it")
    s.add_argument("--name", default="Home", help="what your household is called in chats")
    s.add_argument("--timezone", default="Europe/London")
    s.add_argument("--language", help="the browser's language, e.g. en-GB (default: this computer's)")
    s.add_argument("--models", default="~/sha-models")
    s.add_argument(
        "--device", choices=["gpu", "cpu"], default="gpu", help="where the model runs: the GPU, or RAM (slower)"
    )
    s.add_argument(
        "--model", choices=list(MODEL_FILES), help="the model to start on (default: the best this machine runs)"
    )
    s.add_argument("--app", default="https://app.sha.axxlabs.ai", help="where pairing links open the sha app")
    s.add_argument(
        "--updates",
        choices=list(UPDATES),
        default="auto",
        help="release installs: install new releases when idle (auto), only say one is out (notify), or never ask",
    )
    s.add_argument("--force", action="store_true")
    s.set_defaults(fn=cmd_init)
    inst = sub.add_parser("install", help="build the agent and install the systemd units")
    inst.add_argument(
        "--when-idle",
        type=float,
        nargs="?",
        const=IDLE_SECONDS / 60,
        metavar="MINUTES",
        help="wait until nobody has used sha for this long (default 0.5) and no card waits, then build, install "
        "and restart the agent; one waiter at a time",
    )
    inst.set_defaults(fn=cmd_install)
    sub.add_parser("uninstall", help="remove the systemd units (keeps your data)").set_defaults(fn=cmd_uninstall)
    for action in ("start", "stop", "restart"):
        sub.add_parser(action, help=f"{action} sha").set_defaults(fn=lambda a, x=action: systemctl(x))
    sub.add_parser("status", help="what's running").set_defaults(fn=cmd_status)
    s = sub.add_parser("logs", help="follow a service's log")
    s.add_argument("service", nargs="?", default="agent", choices=["agent", "llm", "browser"])
    s.set_defaults(fn=cmd_logs)
    s = sub.add_parser("pair", help="pair a person's device: shows a QR code to scan")
    s.add_argument("name", help="the person, e.g. Ana (a new name creates their account)")
    s.add_argument("--no-qr", action="store_true", help="print only the link")
    s.set_defaults(fn=cmd_pair)
    sub.add_parser("accounts", help="list accounts").set_defaults(fn=cmd_accounts)
    s = sub.add_parser("devices", help="list a person's devices")
    s.add_argument("account", help="name or id (see `sha accounts`)")
    s.set_defaults(fn=cmd_devices)
    s = sub.add_parser("revoke", help="unpair one device")
    s.add_argument("account")
    s.add_argument("device", help="device id prefix or name (see `sha devices`)")
    s.set_defaults(fn=cmd_revoke)
    for name, fn in (("export", cmd_export), ("delete", cmd_delete)):
        s = sub.add_parser(name, help=f"{name} an account")
        s.add_argument("account", help="name or id (see `sha accounts`)")
        if name == "delete":
            s.add_argument("--yes", action="store_true", help="don't ask for confirmation")
        s.set_defaults(fn=fn)
    s = sub.add_parser("rename", help="set an account's display name")
    s.add_argument("account")
    s.add_argument("name")
    s.set_defaults(fn=cmd_rename)
    s = sub.add_parser("memory", help="list, import or export an account's memories")
    s.add_argument("action", choices=["list", "import", "export"])
    s.add_argument("account")
    s.add_argument("file", nargs="?")
    s.set_defaults(fn=cmd_memory)
    s = sub.add_parser("preflight", help="check this computer before installing sha")
    s.add_argument("--models", default="~/sha-models", help="where the model files will go")
    s.add_argument(
        "--model", choices=list(MODEL_FILES), help="the model it will run (default: the best this machine runs)"
    )
    s.set_defaults(fn=cmd_preflight)
    s = sub.add_parser("update", help="install the newest release (release installs)")
    s.add_argument("--check", action="store_true", help="only say whether a newer release exists")
    s.add_argument("--timer", action="store_true", help=argparse.SUPPRESS)  # from sha-update.timer
    s.set_defaults(fn=cmd_update)
    s = sub.add_parser("doctor", help="check the setup")
    s.set_defaults(fn=cmd_doctor)
    s = sub.add_parser(
        "mail",
        help="connect a person's Gmail, Google Calendar and Drive",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description="""Gmail, per person. Once per household, make a Google OAuth client:
  1. https://console.cloud.google.com: create a project, enable the Gmail, Google Calendar, Google Drive,
     Google Docs and Google Sheets APIs.
  2. Google Auth Platform: Branding (app name "sha"), Audience "External", then Publish app
     ("In production"; it stays unverified, which is fine for your household: Google shows a warning).
  3. (Optional) Data access: the scopes gmail.readonly, gmail.compose, gmail.modify, calendar.events,
     calendar.calendarlist.readonly and drive.
  4. Clients: create an OAuth client of type "Desktop app" and download its JSON.
  5. sha mail setup --client <that file>
Then each person: Settings → Connections → Connect in the app, or sha mail connect <person> here.""",
    )
    s.add_argument("action", choices=["setup", "connect", "disconnect", "status"])
    s.add_argument("account", nargs="?", help="the person (for connect and disconnect)")
    s.add_argument("--client", help="for setup: the OAuth client JSON downloaded from Google Cloud")
    s.add_argument(
        "--services",
        help="for connect: what this person lets sha use, comma-separated from gmail, calendar, drive (default: all "
        "three); they can still untick any box on Google's page",
    )
    s.add_argument(
        "--email",
        help="for connect: suggest this Google account on the sign-in page; for disconnect: only this address "
        "(without it, every connected account of the person)",
    )
    s.set_defaults(fn=cmd_mail)
    s = sub.add_parser("recovery-key", help="show the recovery code for your data key")
    s.add_argument("--show", action="store_true", help="really print it")
    s.set_defaults(fn=cmd_recovery_key)
    s = sub.add_parser("restore", help="seal a recovery code (from stdin) to this computer")
    s.add_argument("--force", action="store_true", help="replace a working key")
    s.set_defaults(fn=cmd_restore)
    s = sub.add_parser("models", help="download a model's files (the default model's, unless one is named)")
    s.add_argument("action", choices=["download"])
    s.add_argument("model", nargs="?", help="e.g. qwen3.6-35b")
    s.set_defaults(fn=cmd_models)
    sub.add_parser("run", help="run the agent (used inside its container)").set_defaults(fn=cmd_run)

    a = p.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    main()
