#!/bin/sh
# Builds Lucid Transfer for Linux as a .deb (Mint, Ubuntu, Pop!_OS, Debian) and an .rpm (Fedora).
# Installing a newer one replaces the older one on its own (same package name, higher version).
#   app/make-packages.sh VERSION OUTDIR      (run from tools/lucid-transfer-linux; needs go, dpkg-deb, rpmbuild)
set -e
VER="$1"; OUT="$2"; REL="$(date -u +%Y%m%d%H%M)"
W="$(mktemp -d)"
GOOS=linux GOARCH=amd64 CGO_ENABLED=0 go build -trimpath -ldflags "-s -w" -o "$W/bin" .

stage() {  # $1 = root folder
  install -Dm755 "$W/bin" "$1/usr/bin/lucid-transfer-for-linux"
  install -Dm644 app/lucid-transfer-for-linux.desktop "$1/usr/share/applications/lucid-transfer-for-linux.desktop"
  install -Dm644 app/lucid-transfer-for-linux.svg "$1/usr/share/icons/hicolor/scalable/apps/lucid-transfer-for-linux.svg"
}

# ---- .deb
D="$W/deb"; stage "$D"; mkdir -p "$D/DEBIAN"
cat > "$D/DEBIAN/control" <<CTL
Package: lucid-transfer
Version: $VER-$REL
Architecture: amd64
Maintainer: Kalique McMillian Productions <support@kaliquemcmillianproductions.com>
Section: utils
Priority: optional
Recommends: xdg-utils, network-manager
Installed-Size: $(du -sk "$D/usr" | cut -f1)
Homepage: https://github.com/kaliquemcmillian/lucid-os
Description: Move from this Linux to Lucid OS
 Lucid Transfer for Linux packs your stuff onto a USB or external drive so Lucid OS can
 bring it in: folders, app settings and browsers, Steam games with their saves, your app
 list, Wi-Fi and wallpaper. Copies only; nothing on this computer is moved or deleted.
CTL
dpkg-deb --root-owner-group --build "$D" "$OUT/Lucid-Transfer-for-Linux.deb"

# ---- .rpm
R="$W/rpm"; mkdir -p "$R/SPECS" "$R/BUILDROOT"
cat > "$R/SPECS/lucid-transfer.spec" <<SPEC
Name: lucid-transfer
Version: $VER
Release: $REL
Summary: Move from this Linux to Lucid OS
License: Proprietary
URL: https://github.com/kaliquemcmillian/lucid-os
BuildArch: x86_64
Recommends: xdg-utils NetworkManager
%global debug_package %{nil}
%global __strip /bin/true

%description
Lucid Transfer for Linux packs your stuff onto a USB or external drive so Lucid OS can
bring it in: folders, app settings and browsers, Steam games with their saves, your app
list, Wi-Fi and wallpaper. Copies only; nothing on this computer is moved or deleted.

%install
cp -a $W/rpmroot/. %{buildroot}/

%files
/usr/bin/lucid-transfer-for-linux
/usr/share/applications/lucid-transfer-for-linux.desktop
/usr/share/icons/hicolor/scalable/apps/lucid-transfer-for-linux.svg
SPEC
stage "$W/rpmroot"
rpmbuild --define "_topdir $R" -bb "$R/SPECS/lucid-transfer.spec" >/dev/null
cp "$R"/RPMS/x86_64/lucid-transfer-*.rpm "$OUT/Lucid-Transfer-for-Linux.rpm"
rm -rf "$W"
echo "made $OUT/Lucid-Transfer-for-Linux.deb and .rpm"
