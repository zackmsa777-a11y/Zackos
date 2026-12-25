#!/usr/bin/env bash
# Build the kernel, configuration and module tree as one installable bundle.
set -euo pipefail
umask 022
out=${1:?Usage: build-kernel.sh --fetch | new-kernel.tar.gz}
if [[ $out != --fetch ]]; then
    out=$(realpath -m "$out")
    [[ ! -e $out ]] || { echo "Choose a new kernel archive path." >&2; exit 1; }
fi
src=$(cd "$(dirname "$0")/../.." && pwd)
read -r _ archive < "$src/system/kernel/linux.sha256"
version=${archive#linux-}
version=${version%.tar.xz}
cache=${ZACKOS_KERNEL_CACHE:-${XDG_CACHE_HOME:-$HOME/.cache}/zackos/kernel}
mkdir -p "$cache"
cache=$(realpath "$cache")
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$work"
if [[ ! -f $cache/$archive ]]; then
    if [[ ${ZACKOS_OFFLINE:-0} == 1 ]]; then
        echo "Missing $archive. Run boot/build-kernel.sh --fetch first." >&2
        exit 1
    fi
    curl --proto '=https' -fLsS --retry 3 "https://cdn.kernel.org/pub/linux/kernel/v${version%%.*}.x/$archive" -o "$archive"
    sha256sum -c "$src/system/kernel/linux.sha256"
    mv "$archive" "$cache/"
fi
(cd "$cache" && sha256sum -c "$src/system/kernel/linux.sha256")
[[ $out != --fetch ]] || exit 0
tar xf "$cache/$archive"
cd "linux-$version"
cp "$src/system/kernel/config-$version-lfs-12.4-bochs-drm.config" .config
make olddefconfig
# The installed disk boots without an initramfs. A SATA driver built as a
# module would be on the very disk it needs to mount.
for symbol in DRM_VIRTIO_GPU DRM_VMWGFX DRM_VBOXVIDEO DRM_BOCHS EFI_STUB EFI_PARTITION VFAT_FS \
              SQUASHFS_ZSTD SQUASHFS_ZLIB OVERLAY_FS BLK_DEV_LOOP ISO9660_FS EXT4_FS SATA_AHCI \
              ATA_PIIX BLK_DEV_SD BLK_DEV_SR VIRTIO_BLK VIRTIO_PCI E1000 DEVTMPFS_MOUNT; do
    grep -qx "CONFIG_$symbol=y" .config || { echo "Missing built-in $symbol" >&2; exit 1; }
done
export KBUILD_BUILD_USER=zackos KBUILD_BUILD_HOST=classic KBUILD_BUILD_VERSION=1
KBUILD_BUILD_TIMESTAMP=$(date -ur Makefile '+%F 00:00:00 UTC')
export KBUILD_BUILD_TIMESTAMP
make -j"${JOBS:-$(nproc)}" bzImage modules
release=$(make -s kernelrelease)
[[ $release == "$version" ]] || { echo "Unexpected kernel release: $release" >&2; exit 1; }
bundle="$work/bundle"
mkdir -p "$bundle/boot" "$bundle/usr/lib"
ln -s usr/lib "$bundle/lib"
make INSTALL_MOD_PATH="$bundle" INSTALL_MOD_STRIP=1 modules_install
[[ -s "$bundle/usr/lib/modules/$release/modules.dep" ]] || { echo "Check that depmod is installed." >&2; exit 1; }
rm -f "$bundle/usr/lib/modules/$release/build" "$bundle/usr/lib/modules/$release/source"
install -m644 arch/x86/boot/bzImage "$bundle/boot/vmlinuz-$release-lfs-12.4"
install -m644 .config "$bundle/boot/config-$release-lfs-12.4"
install -m644 System.map "$bundle/boot/System.map-$release"
tar -C "$bundle" --owner=0 --group=0 --numeric-owner --sort=name --mtime=@0 -czf "$work/kernel.tar.gz" boot usr
mv "$work/kernel.tar.gz" "$out"
