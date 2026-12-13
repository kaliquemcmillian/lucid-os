#!/bin/bash
# Builds the Lucid OS ISO. Run as root on Ubuntu (24.04 or newer).
#   sudo ./build.sh                 full build (xz, smallest ISO)
#   sudo FAST=1 ./build.sh          quick test build (zstd, bigger ISO)
set -euo pipefail

VERSION="${LUCID_VERSION:-1.1.0}"
SUITE=resolute
MIRROR="${MIRROR:-http://archive.ubuntu.com/ubuntu/}"
HERE="$(cd "$(dirname "$0")" && pwd)"
WORK="${WORK:-/srv/lucid}"
CH="$WORK/chroot"
ISO="$WORK/iso"
OUT="${OUT:-$WORK/out}"
NAME="Lucid-OS-${VERSION}-amd64"

[ "$(id -u)" = 0 ] || { echo "Run as root"; exit 1; }
for t in debootstrap mksquashfs xorriso mkfs.vfat mcopy; do command -v $t >/dev/null || MISSING=1; done
[ -z "${MISSING:-}" ] || apt-get install -y debootstrap squashfs-tools xorriso dosfstools mtools

mounts() {
  for m in dev dev/pts proc sys run; do mountpoint -q "$CH/$m" || mount --bind "/$m" "$CH/$m"; done
}
umounts() {
  for m in run sys proc dev/pts dev; do mountpoint -q "$CH/$m" && umount -lf "$CH/$m" || true; done
}
trap umounts EXIT

step() { echo; echo "==== $* ===="; }

if [ -z "${ISO_ONLY:-}" ]; then
# 1. base system
if [ ! -x "$CH/usr/bin/apt-get" ]; then
  step "Base system (Ubuntu $SUITE)"
  mkdir -p "$WORK"
  debootstrap --arch=amd64 --variant=minbase --components=main,restricted,universe,multiverse "$SUITE" "$CH" "$MIRROR"
fi

# 2. packages
mounts
cp /etc/resolv.conf "$CH/etc/resolv.conf" || true
cp "$HERE/config/packages.txt" "$CH/tmp/packages.txt"
if [ ! -f "$CH/var/lib/lucid-packages.done" ]; then
  step "Packages"
  cp "$HERE/scripts/chroot-packages.sh" "$CH/tmp/"
  chroot "$CH" bash /tmp/chroot-packages.sh
  mkdir -p "$CH/var/lib" && touch "$CH/var/lib/lucid-packages.done"
fi

# 3. Lucid OS files + branding
step "Lucid OS branding and tools"
python3 "$HERE/tools/make-search-index.py" || { echo "search index failed"; exit 1; }
cp -a "$HERE/overlay/." "$CH/"
# Build stamp: Update Lucid compares this with the newest release.
# What's New must be valid, or Welcome can't show it.
python3 -c "import json,sys;d=json.load(open('$HERE/overlay/usr/share/lucid/whats-new.json'));ids=[u['id'] for u in d['updates']];sys.exit(0 if ids==sorted(ids,reverse=True) and len(set(ids))==len(ids) else 1)" || { echo "whats-new.json is broken"; exit 1; }
BUILD="${LUCID_BUILD:-$(date -u +%Y%m%d%H%M)}"
mkdir -p "$CH/etc/lucid" "$CH/var/lib/lucid"
printf 'version=%s\nbuild=%s\ncommit=%s\n' "$VERSION" "$BUILD" "$(git -C "$HERE" rev-parse --short HEAD 2>/dev/null || echo unknown)" > "$CH/etc/lucid/build"
( cd "$HERE/overlay" && find . -type f -o -type l | sed 's#^\.##' | sort ) > "$CH/var/lib/lucid/overlay.list"
cp "$HERE/config/packages.txt" "$CH/tmp/packages.txt"
cp "$HERE/scripts/chroot-branding.sh" "$CH/tmp/"
chroot "$CH" env LUCID_VERSION="$VERSION" bash /tmp/chroot-branding.sh
# Every handoff (menu entries, helpers, services, page links, search results) must land somewhere real.
python3 "$HERE/tools/check-handoffs.py" "$CH" || { echo "Broken handoffs: fix them before shipping"; exit 1; }
rm -f "$CH/var/lib/lucid-packages.done" "$CH/etc/resolv.conf"
ln -sf ../run/systemd/resolve/stub-resolv.conf "$CH/etc/resolv.conf"
umounts

# 4. ISO tree
step "ISO layout"
rm -rf "$ISO"; mkdir -p "$ISO"/{casper,boot/grub,EFI/boot,.disk}
KVER=$(ls "$CH"/boot/vmlinuz-* | sort -V | tail -1 | sed 's#.*/vmlinuz-##')
cp "$CH/boot/vmlinuz-$KVER" "$ISO/casper/vmlinuz"
cp "$CH/boot/initrd.img-$KVER" "$ISO/casper/initrd"
echo "Lucid OS ${VERSION} \"Resolute\" - Release amd64 ($(date -u +%Y%m%d))" > "$ISO/.disk/info"
touch "$ISO/.disk/base_installable"
echo "full_cd/single" > "$ISO/.disk/cd_type"

chroot "$CH" dpkg-query -W --showformat='${Package} ${Version}\n' > "$ISO/casper/filesystem.manifest"
du -sx --block-size=1 "$CH" | cut -f1 > "$ISO/casper/filesystem.size"

step "Compressing the system (this is the slow part)"
if [ -n "${FAST:-}" ]; then COMP=(-comp zstd -Xcompression-level 6); else COMP=(-comp xz -b 1M -Xbcj x86); fi
mksquashfs "$CH" "$ISO/casper/filesystem.squashfs" -noappend -e boot/efi "${COMP[@]}" \
  -wildcards -e 'proc/*' -e 'sys/*' -e 'dev/*' -e 'run/*' -e 'tmp/*'
else
  step "Reusing the compressed system"
  rm -rf "$ISO/EFI" "$ISO/boot"; mkdir -p "$ISO"/{boot/grub,EFI/boot}
fi

LSMARG=$(cat "$CH/etc/lucid-lsm" 2>/dev/null || true)
cat > "$ISO/boot/grub/grub.cfg" <<EOF
set default=0
set timeout=5
insmod all_video
insmod gfxterm
insmod gfxmenu
insmod png
set gfxmode=1920x1080,auto
set gfxpayload=keep
loadfont /boot/grub/themes/lucid/inter-16.pf2
loadfont /boot/grub/themes/lucid/inter-20.pf2
loadfont /boot/grub/themes/lucid/inter-24.pf2
terminal_output gfxterm
set theme=/boot/grub/themes/lucid/theme.txt
menuentry "Try or Install Lucid OS" {
  set gfxpayload=keep
  linux /casper/vmlinuz boot=casper quiet splash $LSMARG ---
  initrd /casper/initrd
}
menuentry "Lucid OS - safe graphics" {
  linux /casper/vmlinuz boot=casper nomodeset quiet splash $LSMARG ---
  initrd /casper/initrd
}
if [ "\$grub_platform" = "efi" ]; then
menuentry "Boot from next drive" { exit 1 }
menuentry "BIOS / UEFI settings" { fwsetup }
fi
EOF

mkdir -p "$ISO/boot/grub/themes"
cp -r "$CH/boot/grub/themes/lucid" "$ISO/boot/grub/themes/"

# UEFI (Secure Boot): Ubuntu's signed shim + signed GRUB
SHIM="$CH$(chroot "$CH" readlink -f /usr/lib/shim/shimx64.efi.signed.latest)"
[ -f "$SHIM" ] || SHIM="$CH$(chroot "$CH" readlink -f /usr/lib/shim/shimx64.efi.signed)"
cp "$SHIM" "$ISO/EFI/boot/bootx64.efi"
cp "$CH/usr/lib/shim/mmx64.efi" "$ISO/EFI/boot/mmx64.efi"
cp "$CH/usr/lib/grub/x86_64-efi-signed/gcdx64.efi.signed" "$ISO/EFI/boot/grubx64.efi"
EFIIMG="$WORK/efi.img"; rm -f "$EFIIMG"
mkfs.vfat -C -n LUCID_EFI "$EFIIMG" 16384 >/dev/null
mmd -i "$EFIIMG" ::/EFI ::/EFI/boot
mcopy -i "$EFIIMG" "$ISO"/EFI/boot/* ::/EFI/boot/

# Legacy BIOS
cat > "$WORK/bios-embed.cfg" <<'EOF'
search --file --set=root /.disk/info
configfile ($root)/boot/grub/grub.cfg
EOF
mkdir -p "$ISO/boot/grub/i386-pc"
chroot "$CH" true
cp "$WORK/bios-embed.cfg" "$CH/tmp/bios-embed.cfg"
chroot "$CH" grub-mkstandalone -O i386-pc-eltorito -o /tmp/eltorito.img \
  --install-modules="linux normal iso9660 biosdisk search search_fs_file configfile echo test all_video gfxterm gfxmenu png font part_msdos part_gpt" \
  --modules="linux normal iso9660 biosdisk search search_fs_file configfile" \
  --locales="" --fonts="" "boot/grub/grub.cfg=/tmp/bios-embed.cfg"
mv "$CH/tmp/eltorito.img" "$ISO/boot/grub/i386-pc/eltorito.img"
rm -f "$CH/tmp/bios-embed.cfg"

# 5. ISO
step "Writing ISO"
mkdir -p "$OUT"
xorriso -as mkisofs -r -V "LUCID_OS_${VERSION//./_}" -o "$OUT/$NAME.iso" -J -joliet-long -l -iso-level 3 \
  --grub2-mbr "$CH/usr/lib/grub/i386-pc/boot_hybrid.img" -partition_offset 16 --mbr-force-bootable \
  -append_partition 2 28732ac11ff8d211ba4b00a0c93ec93b "$EFIIMG" -appended_part_as_gpt \
  -c boot.catalog -b boot/grub/i386-pc/eltorito.img -no-emul-boot -boot-load-size 4 -boot-info-table --grub2-boot-info \
  -eltorito-alt-boot -e '--interval:appended_partition_2:::' -no-emul-boot \
  "$ISO"
( cd "$OUT" && sha256sum "$NAME.iso" > "$NAME.iso.sha256" )
step "Done: $OUT/$NAME.iso ($(du -h "$OUT/$NAME.iso" | cut -f1))"
