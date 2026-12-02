#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Axxlabs Limited
#
# Install the key helper and its boot unit (SPEC §3.8.1). Run with sudo from the release (or checkout) folder:
#
#   sudo deploy/setup-key.sh [--owner ACCOUNT]
#
# ACCOUNT runs sha: `sha` on a release install (setup-sha-user.sh calls this), the developer's own login on hot
# staging (the default, the account that ran sudo). It installs /usr/local/libexec/sha-key (root's copy: the
# account can't change it), the sudoers entry that lets ACCOUNT seal the two keys without a password, and
# sha-key.service, which publishes the unsealed keys as /run/sha/* for ACCOUNT at boot. Run it again to change the
# owner or refresh the helper.
set -euo pipefail

SRC="$(cd "$(dirname "$0")" && pwd)"
OWNER="${SUDO_USER:-}"
while [ $# -gt 0 ]; do
  case "$1" in
    --owner) OWNER="$2"; shift 2 ;;
    *) echo "unknown argument: $1 (usage: sudo $0 [--owner ACCOUNT])" >&2; exit 2 ;;
  esac
done
die() { echo "setup-key: $*" >&2; exit 1; }
[ "$(id -u)" -eq 0 ] || die "run it with sudo"
[ -n "$OWNER" ] && [ "$OWNER" != root ] || die "say which account runs sha: --owner ACCOUNT"
OWNER_ID="$(id -u "$OWNER")" || die "no account $OWNER"
command -v systemd-creds >/dev/null || die "systemd-creds is needed (it comes with systemd)"

echo "Key helper for $OWNER"
install -D -m 0755 -o root -g root "$SRC/sha-key" /usr/local/libexec/sha-key
install -d -m 0755 /etc/sha
printf '%s\n' "$OWNER" > /etc/sha/owner

tmp="$(mktemp)"
trap 'rm -f "$tmp"' EXIT
cat > "$tmp" <<SUDO
# sha: $OWNER seals the data key and the browser profiles' key (SPEC §3.8.1). Made by setup-key.sh.
$OWNER ALL=(root) NOPASSWD: /usr/local/libexec/sha-key seal data-key, /usr/local/libexec/sha-key seal profiles-key
SUDO
if command -v visudo >/dev/null; then visudo -cf "$tmp" >/dev/null || die "the sudoers entry doesn't parse"; fi
install -m 0440 -o root -g root "$tmp" /etc/sudoers.d/sha-key

sed -e "s/@OWNER@/$OWNER/g" -e "s/@UID@/$OWNER_ID/g" "$SRC/sha-key.service" > /etc/systemd/system/sha-key.service
systemctl daemon-reload
systemctl enable sha-key.service >/dev/null 2>&1
systemctl restart sha-key.service
echo "Done: sha-key.service is enabled; the keys are published as /run/sha/* at every boot."
