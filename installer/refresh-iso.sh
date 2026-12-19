#!/usr/bin/env bash
# Reuse the released kernel and both SquashFS images for installer and UI work.
set -euo pipefail
umask 022
fail() { printf '%s\n' "$*" >&2; exit 1; }
usage="Usage: $0 ZackOS-i3-v5.11.iso new.iso"
if [[ ${1:-} == --help || ${1:-} == -h ]]; then
    echo "$usage"
    echo "Update the installer, desktop settings and boot menu using an original v5.11 image."
    exit 0
fi
(( $# == 2 )) || fail "$usage"
base=$(realpath -e -- "$1")
[[ -f $base && -r $base ]] || fail "Cannot read the base ISO: $1"
[[ -n $2 && $2 != */ && ! -e $2 && ! -L $2 ]] || fail "Choose a new output ISO path: $2"
out=$(realpath -m -- "$2")
src=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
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
# Copy the device nodes straight between archives so the build can run without root.
bsdtar -cf base.cpio --format newc --exclude zackinstaller --exclude init @old.gz
"$src/package-installer.sh" "$work/zackinstaller"
install -m755 "$src/../system/live/zack-live-init.sh" init
bsdtar -cf - --format newc --uid 0 --gid 0 @base.cpio init zackinstaller |
    gzip -n > initramfs.img

# Replaying HFS+ overlaps the original GPT. Keep the BIOS and EFI boot entries
# and make sure the backup GPT lands at the very end of the image.
xorriso -indev "$base" -outdev output.iso -boot_image any replay -hfsplus off \
    -compliance no_emul_toc -padding included \
    -map initramfs.img /boot/initramfs.img \
    -map zackinstaller/branding/live.cfg /boot/grub/grub.cfg \
    -map zackinstaller/branding/splash.cfg /boot/grub/splash.cfg \
    -map zackinstaller/branding/grub /boot/grub/zackos \
    -uid 0 -gid 0 -commit -end
catalog=$(xorriso -indev output.iso -report_el_torito plain)
grep -q ' BIOS ' <<< "$catalog" || fail "Missing BIOS boot entry."
grep -q ' UEFI ' <<< "$catalog" || fail "Missing UEFI boot entry."
mv -nT -- output.iso "$out"
[[ ! -e output.iso ]] || fail "Output ISO already exists: $out"
