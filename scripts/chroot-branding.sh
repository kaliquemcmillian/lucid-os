#!/bin/bash
# Runs INSIDE the chroot after chroot-packages.sh and after overlay/ has been copied in.
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8
VERSION="${LUCID_VERSION:-1.0}"

# Extra packages added after the first package pass (safe to repeat).
PKGS=$(grep -v '^\s*#' /tmp/packages.txt | grep -v '^\s*$' | tr '\n' ' ')
apt-get -y install $PKGS

# ---- identity: Lucid OS, built on Ubuntu (kept through system updates) ----
if ! dpkg-divert --list /usr/lib/os-release | grep -q lucid; then
  dpkg-divert --package lucid-os --divert /usr/lib/os-release.ubuntu --rename --add /usr/lib/os-release
fi
cat > /usr/lib/os-release <<EOF
PRETTY_NAME="Lucid OS ${VERSION}"
NAME="Lucid OS"
VERSION_ID="${VERSION}"
VERSION="${VERSION}"
VERSION_CODENAME=resolute
ID=ubuntu
ID_LIKE=debian
VARIANT="Lucid OS"
VARIANT_ID=lucid
HOME_URL="https://github.com/kaliquemcmillian/lucid-os"
SUPPORT_URL="https://github.com/kaliquemcmillian/lucid-os/issues"
BUG_REPORT_URL="https://github.com/kaliquemcmillian/lucid-os/issues"
UBUNTU_CODENAME=resolute
LOGO=lucid-os
EOF
ln -sf ../usr/lib/os-release /etc/os-release
cat > /etc/lsb-release <<EOF
DISTRIB_ID=LucidOS
DISTRIB_RELEASE=${VERSION}
DISTRIB_CODENAME=resolute
DISTRIB_DESCRIPTION="Lucid OS ${VERSION}"
EOF
echo "Lucid OS ${VERSION} \\n \\l" > /etc/issue
echo "Lucid OS ${VERSION}" > /etc/issue.net

# ---- privacy: nothing reports back (crash reports, usage stats, news/ads in apt and the terminal) ----
for p in apport apport-gtk whoopsie ubuntu-report popularity-contest kerneloops; do
  dpkg -s $p >/dev/null 2>&1 && apt-get -y purge $p || true
done
rm -f /etc/apt/apt.conf.d/20apt-esm-hook.conf
[ -f /etc/default/motd-news ] && sed -i 's/^ENABLED=.*/ENABLED=0/' /etc/default/motd-news
systemctl disable motd-news.timer 2>/dev/null || true
command -v pro >/dev/null && pro config set apt_news=false >/dev/null 2>&1 || true

# ---- anti-cheat readiness: add the BPF security module to the kernel's list (EAC Linux v2) ----
KCONF=$(ls /boot/config-* | sort -V | tail -1)
LSM=$(sed -n 's/^CONFIG_LSM="\(.*\)"/\1/p' "$KCONF")
case ",$LSM," in *,bpf,*) ;; *) LSM="$LSM,bpf";; esac
sed -i "s#^GRUB_CMDLINE_LINUX_DEFAULT=.*#GRUB_CMDLINE_LINUX_DEFAULT=\"quiet splash lsm=$LSM\"#" /etc/default/grub.d/50-lucid.cfg
echo "lsm=$LSM" > /etc/lucid-lsm

# ---- clean: drop the extra games and apps the desktop package pulls in ----
for p in gnome-2048 aisleriot gnome-mahjongg gnome-mines gnome-sudoku quadrapassel gnome-chess five-or-more four-in-a-row hitori iagno lightsoff swell-foop tali gnome-klotski gnome-nibbles gnome-robots gnome-taquin gnome-tetravex gnome-games hexchat pidgin thunderbird xterm uxterm; do
  dpkg -s $p >/dev/null 2>&1 && apt-get -y purge $p || true
done

# ---- optional: official Firefox (works when the build machine can reach Mozilla) ----
/usr/local/sbin/lucid-install-firefox || echo "Firefox will be installed on first boot instead."

# ---- boot animation ----
update-alternatives --install /usr/share/plymouth/themes/default.plymouth default.plymouth \
  /usr/share/plymouth/themes/lucid/lucid.plymouth 200
update-alternatives --set default.plymouth /usr/share/plymouth/themes/lucid/lucid.plymouth

# ---- Lucid desktop setup (theme, defaults, menu, services) — shared with Update Lucid ----
bash /usr/local/sbin/lucid-refresh
# Lucid's six voices must be there and all speak, or the build stops.
/usr/local/sbin/lucid-voices-admin install
for v in malik john joe simone norma kristin; do
  /usr/local/bin/lucid-say --voice "$v" --out /tmp/voice-check.wav "Hi, I'm here to help you install Lucid." || { echo "ERROR: voice $v failed"; exit 1; }
  [ "$(stat -c %s /tmp/voice-check.wav)" -gt 40000 ] || { echo "ERROR: voice $v made no sound"; exit 1; }
done
rm -f /tmp/voice-check.wav
# Name lookups must work on first boot (no internet otherwise): fail the build if the resolver is missing.
[ -f /usr/lib/systemd/system/systemd-resolved.service ] || { echo "ERROR: systemd-resolved missing"; exit 1; }

# ---- pro audio: JACK apps run through PipeWire, low-latency settings, realtime for the audio group ----
for f in /usr/share/doc/pipewire/examples/ld.so.conf.d/pipewire-jack-*.conf; do
  [ -f "$f" ] && cp "$f" /etc/ld.so.conf.d/
done
ldconfig

# ---- Windows programs: Wine 11 from WineHQ (Ubuntu's own Wine 10.0 crashes when it sets up on this release) ----
WINEHQ_FP=D43F640145369C51D786DDEA76F1A20FF987672F
winehq_ok=0
if curl -fsSL https://dl.winehq.org/wine-builds/winehq.key -o /tmp/winehq.key &&
   gpg --show-keys --with-colons /tmp/winehq.key 2>/dev/null | grep -q "fpr:*:*:*:*:*:*:*:*:$WINEHQ_FP:"; then
  mkdir -p /etc/apt/keyrings
  gpg --dearmor < /tmp/winehq.key > /etc/apt/keyrings/winehq-archive.key
  cat > /etc/apt/sources.list.d/winehq-resolute.sources <<'EOF'
Types: deb
URIs: https://dl.winehq.org/wine-builds/ubuntu
Suites: resolute
Components: main
Architectures: amd64 i386
Signed-By: /etc/apt/keyrings/winehq-archive.key
EOF
  apt-get update
  if apt-get -y install --install-recommends winehq-stable; then
    winehq_ok=1
  fi
fi
rm -f /tmp/winehq.key
if [ $winehq_ok = 1 ]; then
  # Ubuntu's Wine packages are replaced; winetricks comes straight from its project (the Ubuntu one requires Ubuntu's Wine).
  apt-get -y purge winetricks wine wine64 wine32:i386 libwine libwine:i386 wine-common 2>/dev/null || true
  # Removing Ubuntu's Wine also removes the shared /usr/bin/wine* links: put WineHQ's back.
  apt-get -y install --reinstall --install-recommends winehq-stable wine-stable
  for b in /opt/wine-stable/bin/*; do
    [ -e "/usr/bin/$(basename "$b")" ] || ln -s "$b" "/usr/bin/$(basename "$b")"
  done
  command -v wine && command -v wineboot || { echo "ERROR: Wine commands missing"; exit 1; }
  # Wine's .NET (mono) and web (gecko) parts built in, so Wine never asks to download them.
  AW=/opt/wine-stable/lib/wine/x86_64-windows/appwiz.cpl
  MONO=$(strings -el "$AW" | sed -n 's/^wine-mono-\(.*\)-x86\.msi$/\1/p' | head -1)
  GECKO=$(strings -el "$AW" | sed -n 's/^wine-gecko-\(.*\)-x86_64\.msi$/\1/p' | head -1)
  mkdir -p /usr/share/wine/mono /usr/share/wine/gecko
  [ -n "$MONO" ] && curl -fsSL "https://dl.winehq.org/wine/wine-mono/$MONO/wine-mono-$MONO-x86.msi" -o "/usr/share/wine/mono/wine-mono-$MONO-x86.msi" || echo "WARNING: wine-mono download failed"
  for a in x86 x86_64; do
    [ -n "$GECKO" ] && curl -fsSL "https://dl.winehq.org/wine/wine-gecko/$GECKO/wine-gecko-$GECKO-$a.msi" -o "/usr/share/wine/gecko/wine-gecko-$GECKO-$a.msi" || echo "WARNING: wine-gecko $a download failed"
  done
  echo "Wine add-ons: mono $MONO, gecko $GECKO"; ls -la /usr/share/wine/mono /usr/share/wine/gecko
  curl -fsSL https://raw.githubusercontent.com/Winetricks/winetricks/master/src/winetricks -o /usr/local/bin/winetricks && chmod 755 /usr/local/bin/winetricks
  echo "Wine: $(wine --version 2>/dev/null) from WineHQ"
else
  echo "WARNING: WineHQ unavailable; using Ubuntu's Wine with its 32-bit half."
  rm -f /etc/apt/sources.list.d/winehq-resolute.sources /etc/apt/keyrings/winehq-archive.key
  apt-get update
  apt-get -y install wine32:i386 || true
fi

# WineASIO: Windows DAWs and plugins see your audio interface as an ASIO device (64-bit).
WA=/tmp/wineasio
if [ -d /opt/wine-stable/lib/wine ]; then
  W=/opt/wine-stable/lib/wine; WDEV=wine-stable-dev
  WINC="/opt/wine-stable/include/wine/windows -I/opt/wine-stable/include/wine -I/opt/wine-stable/include"
  export PATH="/opt/wine-stable/bin:$PATH"
else
  W=/usr/lib/x86_64-linux-gnu/wine; WDEV="wine64-tools libwine-dev"
  WINC="/usr/include/wine/wine/windows -I/usr/include/wine/wine"   # Ubuntu keeps Wine's headers one level deeper
fi
apt-get -y install --no-install-recommends $WDEV gcc make git || true
if git clone --depth 1 --branch v1.3.0 https://github.com/wineasio/wineasio.git $WA 2>/dev/null ||
   git clone --depth 1 https://github.com/wineasio/wineasio.git $WA; then
  if (cd $WA && make 64 WINEBUILD_INCLUDEDIR="$WINC" >/tmp/wineasio.log 2>&1); then
    cp $WA/build64/wineasio64.dll $W/x86_64-windows/
    cp $WA/build64/wineasio64.dll.so $W/x86_64-unix/
    ln -sf wineasio64.dll.so $W/x86_64-unix/wineasio64.so
    install -m755 $WA/wineasio-register /usr/bin/wineasio-register
    echo "WineASIO installed."
  else
    echo "WARNING: WineASIO didn't build:"; tail -20 /tmp/wineasio.log
  fi
fi
[ "$WDEV" = wine-stable-dev ] || apt-get -y purge wine64-tools libwine-dev || true
[ "$WDEV" = wine-stable-dev ] && { apt-get -y purge wine-stable-dev || true; }
rm -rf $WA

# yabridge: Windows VST2/VST3/CLAP plugins inside Linux DAWs (Ardour, Bitwig, Reaper…).
YB=https://github.com/robbert-vdh/yabridge/releases/download/5.1.1/yabridge-5.1.1.tar.gz
if [ -n "$YB" ] && curl -fsSL "$YB" -o /tmp/yabridge.tar.gz; then
  mkdir -p /tmp/yb && tar -xzf /tmp/yabridge.tar.gz -C /tmp/yb
  for f in /tmp/yb/yabridge/*; do
    case "$(basename $f)" in
      *.so) install -m644 "$f" /usr/lib/ ;;
      yabridgectl|yabridge-host*|yabridge-group*) install -m755 "$f" /usr/bin/ ;;
    esac
  done
  rm -rf /tmp/yb /tmp/yabridge.tar.gz
  echo "yabridge installed."
else
  echo "WARNING: yabridge download failed."
fi
# first-boot service is enabled by the installer, not in the live session
systemctl disable lucid-firstboot.service 2>/dev/null || true

# Live user may use the installer without a password prompt.
echo 'lucid ALL=(ALL) NOPASSWD: ALL' > /etc/sudoers.d/lucid-live
chmod 440 /etc/sudoers.d/lucid-live
# ...and that rule never reaches an installed system.
sed -i 's#"-rm -f /etc/xdg/autostart/lucid-live-desktop.desktop"#"-rm -f /etc/xdg/autostart/lucid-live-desktop.desktop /etc/sudoers.d/lucid-live"#' /etc/calamares/modules/shellprocess_lucid.conf

# Kernel + initramfs with the new boot animation.
if command -v update-initramfs >/dev/null; then update-initramfs -u -k all; else dracut --regenerate-all --force; fi

apt-get -y autoremove --purge
apt-get clean
rm -rf /tmp/* /var/tmp/* /var/lib/apt/lists/*_Packages /var/lib/apt/lists/*_Sources
truncate -s 0 /etc/machine-id
rm -f /var/lib/dbus/machine-id
