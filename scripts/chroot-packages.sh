#!/bin/bash
# Runs INSIDE the Lucid OS chroot. Installs every package in config/packages.txt.
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8

cat > /etc/apt/sources.list.d/ubuntu.sources <<'EOF'
Types: deb
URIs: http://archive.ubuntu.com/ubuntu/
Suites: resolute resolute-updates resolute-backports
Components: main restricted universe multiverse
Signed-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg

Types: deb
URIs: http://security.ubuntu.com/ubuntu/
Suites: resolute-security
Components: main restricted universe multiverse
Signed-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg
EOF
rm -f /etc/apt/sources.list

# Lucid OS never uses snaps (they can't be pre-loaded into a custom ISO).
cat > /etc/apt/preferences.d/no-snap.pref <<'EOF'
Package: snapd
Pin: release a=*
Pin-Priority: -10
EOF

echo "lucid-os" > /etc/hostname
dpkg --add-architecture i386
apt-get update

# Steam's license question, answered ahead of time so the build never stops.
echo "steam steam/question select I AGREE" | debconf-set-selections
echo "steam steam/license note ''" | debconf-set-selections
echo "keyboard-configuration keyboard-configuration/layoutcode string us" | debconf-set-selections

apt-get -y install --no-install-recommends systemd-sysv apt-utils dialog
apt-get -y full-upgrade

PKGS=$(grep -v '^\s*#' /tmp/packages.txt | grep -v '^\s*$' | tr '\n' ' ')
apt-get -y install $PKGS || { apt-get update; apt-get -y install $PKGS; } || { sleep 30; apt-get update; apt-get -y install --fix-missing $PKGS; }

# Nothing snap-based slipped in.
if dpkg -l snapd 2>/dev/null | grep -q '^ii'; then apt-get -y purge snapd; fi

locale-gen en_US.UTF-8
update-locale LANG=en_US.UTF-8

apt-get -y autoremove --purge
apt-get clean
