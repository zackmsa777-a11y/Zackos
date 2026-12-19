#!/usr/bin/env bash
# Build BIOS and UEFI media from a verified ZackOS base and one kernel bundle.
set -euo pipefail
umask 022
fail() { printf '%s\n' "$*" >&2; exit 1; }
(( $# == 2 || $# == 3 )) || fail "Usage: $0 v5.7-or-v5.8.iso new.iso [desktop.img | --console-only]"
base=$(realpath -e -- "$1")
[[ -f $base && -r $base ]] || fail "Cannot read the base ISO: $1"
[[ -n $2 && $2 != */ && ! -e $2 && ! -L $2 ]] || fail "Choose a new output ISO path: $2"
out=$(realpath -m -- "$2")
[[ -d ${out%/*}/ && -w ${out%/*}/ ]] || fail "Output directory missing or unwritable: ${out%/*}/"
desktop=${3:-}
kernel=${ZACKOS_KERNEL_BUNDLE:-}
if [[ -n $desktop && $desktop != --console-only ]]; then
    [[ -f $desktop && -s $desktop && -r $desktop ]] || fail "Cannot read the desktop image: $desktop"
fi
if [[ -n $kernel ]]; then
    [[ -f $kernel && -s $kernel && -r $kernel ]] || fail "Cannot read the kernel bundle: $kernel"
fi
level=${ZACKOS_ZSTD_LEVEL:-9}
[[ $level =~ ^([1-9]|1[0-9]|2[0-2])$ ]] || fail "ZACKOS_ZSTD_LEVEL must be between 1 and 22."
(( EUID == 0 )) || fail "Run as root to preserve the base filesystem ownership and device nodes."
for tool in xorriso unsquashfs mksquashfs cpio gzip grub-mkrescue; do
    command -v "$tool" >/dev/null || fail "Missing build tool: $tool"
done
src=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
sum=$(sha256sum < "$base")
sum=${sum%% *}
case $sum in
    414a7c4ddaaa10c95444c48534468d8250dea761718b7b88089595180de70c61) version=5.7 ;;
    c5983503f08831e319312c1e07ff422d17fdbdd6280d3996e35adfffa2f5865f) version=5.8 ;;
    *) fail "Unrecognized ZackOS base ISO checksum" ;;
esac
work=$(mktemp -d)
stage=
trap 'rm -rf -- "$work" "$stage"' EXIT
layout="$work/iso"
root="$work/root"
mkdir -p "$layout/boot/grub" "$work/initrd"
extract=(-extract /boot/initramfs.img "$work/old-init.gz")
if [[ -z $desktop && $version == 5.8 ]]; then
    extract+=(-extract /desktop.img "$layout/desktop.img")
fi
# Read contiguous SquashFS data directly from the verified ISO. Multi-section
# files can span several adjacent 2048-byte extents on large release images.
lba=$(xorriso -osirrox on -indev "$base" "${extract[@]}" -find /squash.img -exec report_lba |
    awk -F, '/^File data lba:/ {
        if (!count++) first = $2
        else if ($2 != end) fragmented = 1
        end = $2 + $3
    } END { if (count && !fragmented) print first + 0 }')
if [[ $desktop != --console-only ]]; then
    if [[ -n $desktop ]]; then
        cp --reflink=auto -- "$desktop" "$layout/desktop.img"
    elif [[ $version == 5.7 ]]; then
        "$src/live/build-desktop.sh" "$layout/desktop.img"
    fi
    meta=usr/local/share/zackos-media
    unsquashfs -processors 1 -quiet -no-progress -d "$work/desktop" "$layout/desktop.img" \
        "$meta/profile" "$meta/registration"
    if [[ ! -s $work/desktop/$meta/registration ]] ||
        ! grep -Eq '^/nix/store/[a-z0-9]{32}-[A-Za-z0-9+._?-]+$' "$work/desktop/$meta/profile"; then
        fail "Missing or invalid offline desktop metadata."
    fi
fi
if [[ -z $kernel ]]; then
    kernel="$work/kernel.tar.gz"
    "$src/boot/build-kernel.sh" "$kernel"
fi
if [[ $lba =~ ^[0-9]+$ ]]; then
    squash=(-offset "$((lba * 2048))" "$base")
else
    xorriso -osirrox on -indev "$base" -extract /squash.img "$work/base.img"
    squash=("$work/base.img")
fi
# Skip discarded files and old kernels, modules and installer versions entirely.
unsquashfs -no-progress -strict-errors -d "$root" -excludes "${squash[@]}" \
    build.log build_ch8.log ch5_output.log ch6_output.log ch8_output.log cmake_build.log \
    'boot/vmlinuz-*' 'boot/config-*' 'boot/System.map-*' usr/lib/modules usr/local/lib/zackos-installer
rm -f "$work/base.img"
tar --no-same-owner -xzf "$kernel" -C "$root"
kernels=("$root"/boot/vmlinuz-*)
[[ ${#kernels[@]} == 1 && -f ${kernels[0]} && -s ${kernels[0]} && ! -L ${kernels[0]} ]] ||
    fail "The kernel bundle must contain exactly one nonempty boot/vmlinuz-* file."
cp "${kernels[0]}" "$layout/boot/vmlinuz"
"$src/boot/build-support.sh" "$root"
# Read the original busybox archive; earlier remasters appended installer overlays.
gzip -dc "$work/old-init.gz" > "$work/old-init.cpio"
(cd "$work/initrd" && cpio -idm --quiet --no-absolute-filenames < "$work/old-init.cpio")
rm -rf "$work/initrd/zackinstaller"
"$src/package-installer.sh" "$work/initrd/zackinstaller"
install -m755 "$src/../system/live/zack-live-init.sh" "$work/initrd/init"
mkdir -p "$root/usr/local/lib"
cp -a "$work/initrd/zackinstaller" "$root/usr/local/lib/zackos-installer"
install -Dm755 "$work/initrd/zackinstaller/zackinstall" "$root/usr/local/bin/zackinstall"
(cd "$work/initrd" && find . -print0 | cpio --null --quiet -o -H newc --owner=0:0 | gzip -n > "$layout/boot/initramfs.img")
mksquashfs "$root" "$layout/squash.img" -exit-on-error -noappend -no-progress -comp zstd -Xcompression-level "$level" -b 256K
# Compare the actual boot images after packing, including the kernel inside SquashFS.
unsquashfs -cat "$layout/squash.img" "boot/${kernels[0]##*/}" | cmp - "$layout/boot/vmlinuz"
branding="$work/initrd/zackinstaller/branding"
cp "$branding/live.cfg" "$layout/boot/grub/grub.cfg"
cp "$branding/splash.cfg" "$layout/boot/grub/"
cp -R "$branding/grub" "$layout/boot/grub/zackos"
rm -rf -- "$root" "$work/initrd"

# Keep the final rename on one filesystem and never replace a concurrent build.
stage=$(mktemp -d -- "${out%/*}/.zackos-iso.XXXXXXXX")
grub-mkrescue -o "$stage/output.iso" "$layout"
catalog=$(xorriso -indev "$stage/output.iso" -report_el_torito plain)
grep -q ' BIOS ' <<< "$catalog" || fail "Missing BIOS boot entry."
grep -q ' UEFI ' <<< "$catalog" || fail "Missing UEFI boot entry."
mv -nT -- "$stage/output.iso" "$out"
[[ ! -e $stage/output.iso ]] || fail "Output ISO already exists: $out"
