#!/usr/bin/env bash
# Keep the released userspace and offline applications. Replace both kernels.
set -euo pipefail
umask 022
fail() { printf '%s\n' "$*" >&2; exit 1; }
usage="Usage: $0 ZackOS-i3-v5.11.iso new.iso"
if [[ ${1:-} == --help || ${1:-} == -h ]]; then
    echo "$usage"
    echo "Rebuild Classic with the LTS kernel, installer and desktops using an original v5.11 image."
    exit 0
fi
(( $# == 2 )) || fail "$usage"
base=$(realpath -e -- "$1")
[[ -f $base && -r $base ]] || fail "Cannot read the base ISO: $1"
[[ -n $2 && $2 != */ && ! -e $2 && ! -L $2 ]] || fail "Choose a new output ISO path: $2"
out=$(realpath -m -- "$2")
src=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
kernel=${ZACKOS_KERNEL_BUNDLE:-}
if [[ -n $kernel ]]; then
    kernel=$(realpath -e -- "$kernel")
    [[ -f $kernel && -r $kernel ]] || fail "Cannot read kernel archive: $kernel"
fi
for tool in bsdtar xorriso gzip sha256sum; do
    command -v "$tool" >/dev/null || fail "Missing build tool: $tool"
done
digest=$(sha256sum < "$base")
[[ ${digest%% *} == 28c57229d7ef9fa854c5b233a4ff74d467b2a805e46b4c05f6ef8e8d38a0295e ]] ||
    fail "Expected the original ZackOS v5.11 i3 ISO. Check its SHA-256."

work=$(mktemp -d -- "${out%/*}/.zackos-refresh.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
cd "$work"
xorriso -osirrox on -indev "$base" -extract /boot/initramfs.img old.gz
for tool in sqfs2tar tar2sqfs unsquashfs; do
    command -v "$tool" >/dev/null || fail "Missing build tool: $tool"
done
if [[ -z $kernel ]]; then
    kernel=$work/kernel.tar.gz
    "$src/boot/build-kernel.sh" "$kernel"
fi
mkdir bundle
tar --no-same-owner -C bundle -xzf "$kernel"
version=$("$src/boot/check-kernel.sh" bundle)
image=boot/vmlinuz-$version-lfs-12.4
modules=usr/lib/modules/$version
bsdtar --uid 0 --gid 0 -cf kernel.tar -C bundle "$image" "boot/config-$version-lfs-12.4" \
    "boot/System.map-$version" "$modules"

# Keep device nodes, hard links and file modes in the archive stream. Extracting
# the LFS root as the build user would lose the console device and setuid bits.
xorriso -osirrox on -indev "$base" -extract /squash.img base.sqfs
sqfs2tar --no-skip base.sqfs |
    bsdtar -cf - --format pax --exclude 'boot/*-6.16.1*' --exclude usr/lib/modules/6.16.1 \
        --exclude usr/local/lib/zackos-installer --exclude usr/local/bin/zackinstall @- @kernel.tar |
    tar2sqfs -qs -j "${JOBS:-$(nproc)}" -c zstd -X level=9 -b 262144 -e squash.img
unsquashfs -cat squash.img "$image" | cmp - "bundle/$image"
unsquashfs -cat squash.img "$modules/modules.dep" | cmp - "bundle/$modules/modules.dep"
rm -f base.sqfs
# Copy the device nodes straight between archives so the build can run without root.
bsdtar -cf base.cpio --format newc --exclude zackinstaller --exclude init @old.gz
"$src/package-installer.sh" "$work/zackinstaller"
"$src/musl/build-desktop.py" "$work/zackinstaller" "$work/musl"
install -m755 "$src/../system/live/zack-live-init.sh" init
bsdtar -cf - --format newc --uid 0 --gid 0 @base.cpio init zackinstaller |
    gzip -n > initramfs.img

# Replaying HFS+ overlaps the original GPT. Keep the BIOS and EFI boot entries
# and make sure the backup GPT lands at the very end of the image.
xorriso -indev "$base" -outdev output.iso -boot_image any replay -hfsplus off \
    -compliance no_emul_toc -padding included \
    -map "bundle/$image" /boot/vmlinuz \
    -map squash.img /squash.img \
    -map initramfs.img /boot/initramfs.img \
    -map musl /musl \
    -map zackinstaller/branding/live.cfg /boot/grub/grub.cfg \
    -map zackinstaller/branding/splash.cfg /boot/grub/splash.cfg \
    -map zackinstaller/branding/grub /boot/grub/zackos \
    -uid 0 -gid 0 -commit -end
catalog=$(xorriso -indev output.iso -report_el_torito plain)
grep -q ' BIOS ' <<< "$catalog" || fail "Missing BIOS boot entry."
grep -q ' UEFI ' <<< "$catalog" || fail "Missing UEFI boot entry."
mv -nT -- output.iso "$out"
[[ ! -e output.iso ]] || fail "Output ISO already exists: $out"
