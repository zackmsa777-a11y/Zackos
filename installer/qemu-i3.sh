#!/usr/bin/env bash
set -euo pipefail

usage() {
    printf 'Usage: %s DISK.qcow2 [INSTALLER.iso]\n       %s --try INSTALLER.iso\n' "$0" "$0"
    printf 'With an ISO, create a 24 GiB disk if needed. With --try, discard the disk on exit.\n'
    printf 'Set ZACKOS_QEMU_3D=1 to enable 3D with GTK and VirGL.\n'
}

fail() {
    printf '%s: %s\n' "${0##*/}" "$1" >&2
    exit 1
}

if (( $# < 1 || $# > 2 )); then
    usage >&2
    exit 2
fi
case $1 in
    -h|--help) usage; exit 0 ;;
    --try) (( $# == 2 )) || { usage >&2; exit 2; } ;;
    ''|--*) usage >&2; exit 2 ;;
esac

case ${ZACKOS_QEMU_3D:-0} in
    0) video=(-vga virtio) ;;
    1) video=(-device virtio-vga-gl -display "gtk,gl=on") ;;
    *) echo "Set ZACKOS_QEMU_3D to 0 or 1." >&2; exit 2 ;;
esac

media=()
if (( $# == 2 )); then
    iso=$2
    [[ -f $iso && -r $iso && -s $iso ]] || fail "Expected a readable, nonempty installer ISO at $iso"
    # QEMU reads commas as option separators, even in the middle of a filename.
    [[ $iso == /* ]] || iso=./$iso
    media=(-drive "file=${iso//,/,,},format=raw,media=cdrom,readonly=on,if=ide,index=2" -boot once=d)
fi

command -v qemu-system-x86_64 >/dev/null || fail "Install qemu-system-x86_64 to start ZackOS."
if [[ $1 == --try ]]; then
    # The installer reboots the guest. Keep the temporary disk until QEMU exits.
    drive="file.driver=null-co,file.read-zeroes=on,file.size=24G,format=raw,snapshot=on"
    echo "Temporary VM. Closing QEMU discards the entire 24 GiB disk." >&2
else
    disk=$1
    [[ $disk == /* ]] || disk=./$disk
    if [[ ! -e $disk && ! -L $disk ]]; then
        (( $# == 2 )) || fail "Disk $disk does not exist. Supply an installer ISO to create it."
        command -v qemu-img >/dev/null || fail "Install qemu-img to create $disk"
        qemu-img create -f qcow2 "$disk" 24G
    fi
    [[ -f $disk && -r $disk && -w $disk ]] || fail "Expected a readable, writable disk image at $disk"
    [[ $# == 1 || ! $disk -ef $iso ]] || fail "Choose separate files for the disk and installer ISO."
    drive="file=${disk//,/,,},format=qcow2"
fi

# Seeing /dev/kvm inside a VM doesn't mean we can use it. Leave TCG as a fallback.
accel=tcg
if [[ -c /dev/kvm && -r /dev/kvm && -w /dev/kvm ]]; then
    accel=kvm:tcg
else
    echo "KVM unavailable. Starting with software emulation, which may take several minutes." >&2
fi
exec qemu-system-x86_64 -name ZackOS -machine "pc,accel=$accel" -cpu max -smp 2 -m 4096 \
    "${video[@]}" -device virtio-tablet-pci \
    -drive "$drive,if=virtio" -nic user,model=virtio-net-pci \
    -serial mon:stdio "${media[@]}"
