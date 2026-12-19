#!/bin/sh
# ZackOS live init: Debian-style labeled persistence, ZackOS-owned boot flow.
# Probe boot media read-only. Only an opted-in persistence volume is writable.
export PATH=/bin:/sbin:/usr/bin:/usr/sbin

log() { echo "[ZackOS live] $*"; }
rescue() {
    log "$*"
    log "Starting the recovery shell."
    exec /bin/sh
}

mount -t proc proc /proc || rescue "Cannot read the boot settings."
mount -t sysfs sysfs /sys || rescue "Cannot enumerate storage devices."
mount -t devtmpfs devtmpfs /dev || rescue "Cannot access storage devices."
cmdline=" $(cat /proc/cmdline) "

mkdir -p /mnt/cdrom /mnt/squash /mnt/persist /mnt/overlay /newroot

# sysfs lists whole disks and partitions (including nvme0n1p1) separately.
# Run the probe in this shell so it can keep the first successful mount.
scan_devices() {
    for node in /sys/class/block/*; do
        case "$node" in */loop*|*/ram*|*/zram*) continue ;; esac
        dev=/dev/${node##*/}
        [ -b "$dev" ] && "$@" "$dev" && return 0
    done
    return 1
}

try_media() {
    mount -t "$1" -o "$2" "$3" /mnt/cdrom 2>/dev/null || return 1
    if [ -f /mnt/cdrom/squash.img ]; then
        if mount -t squashfs -o loop,ro /mnt/cdrom/squash.img /mnt/squash; then
            CDDEV="$3"
            return 0
        fi
        log "Could not read squash.img on $3."
    fi
    umount /mnt/cdrom || rescue "Could not release $3."
    return 1
}

# Check the ISO first, then extracted USB media. Even a read-only ext4
# mount can replay a journal unless noload is set. Retry slow controllers.
attempt=0
until scan_devices try_media iso9660 ro ||
      scan_devices try_media vfat ro ||
      scan_devices try_media ext4 ro,noload; do
    [ "$attempt" -lt 10 ] || rescue "No readable squash.img found. Check the ZackOS USB drive or DVD."
    [ "$attempt" -ne 0 ] || log "Waiting for the ZackOS USB drive or DVD..."
    sleep 1
    attempt=$((attempt + 1))
done
log "Boot media: $CDDEV"

# Debian-style persistence: only a filesystem explicitly labeled ZACKPERSIST
# and containing persistence.conf is eligible. A blank target disk is never
# formatted or mounted here. The tiny initramfs has no blkid, so use the
# userspace copy from the already-mounted ZackOS squashfs through chroot.
probe_label() {
    if command -v blkid >/dev/null 2>&1; then
        blkid -s LABEL -o value "$1" 2>/dev/null
    elif [ -x /mnt/squash/usr/sbin/blkid ] && [ -x /bin/busybox ]; then
        /bin/busybox chroot /mnt/squash /usr/sbin/blkid -s LABEL -o value "$1" 2>/dev/null
    else
        echo ""
    fi
}

try_persistence() {
    [ "$1" != "$CDDEV" ] || return 1
    [ "$(probe_label "$1")" = ZACKPERSIST ] || return 1
    mount -t ext4 -o ro,noload "$1" /mnt/persist 2>/dev/null || return 1
    if [ ! -f /mnt/persist/persistence.conf ] || [ -L /mnt/persist/persistence.conf ]; then
        umount /mnt/persist || rescue "Could not release $1."
        return 1
    fi
    umount /mnt/persist || rescue "Could not release $1."
    mount -t ext4 -o rw "$1" /mnt/persist || return 1
    PERSISTDEV="$1"
}

PERSISTDEV=""
case "$cmdline" in
    *" zackos.persistence=0 "*) ;;
    *)
        # Make devices visible to blkid inside the read-only base image.
        if command -v blkid >/dev/null 2>&1; then
            scan_devices try_persistence
        elif mount --bind /dev /mnt/squash/dev; then
            scan_devices try_persistence
            umount /mnt/squash/dev || rescue "Cannot release the device directory."
        fi ;;
esac

if [ -n "$PERSISTDEV" ]; then
    log "Persistence: $PERSISTDEV (LABEL=ZACKPERSIST)"
    mkdir -p /mnt/persist/upper /mnt/persist/work || rescue "Cannot prepare $PERSISTDEV. Try compatibility mode."
    UPPERDIR=/mnt/persist/upper
    WORKDIR=/mnt/persist/work
else
    log "Live changes stay in RAM until shutdown."
    mount -t tmpfs -o size=1024M tmpfs /mnt/overlay || rescue "Cannot allocate storage for live changes."
    mkdir -p /mnt/overlay/upper /mnt/overlay/work
    UPPERDIR=/mnt/overlay/upper
    WORKDIR=/mnt/overlay/work
fi

LOWER=/mnt/squash
if [ -f /mnt/cdrom/desktop.img ]; then
    mkdir -p /mnt/desktop
    if mount -t squashfs -o loop,ro /mnt/cdrom/desktop.img /mnt/desktop; then
        LOWER=/mnt/desktop:/mnt/squash
    else
        log "Cannot read the desktop image. Continuing with the text installer."
    fi
fi
mount -t overlay overlay -o "lowerdir=$LOWER,upperdir=$UPPERDIR,workdir=$WORKDIR" /newroot ||
    rescue "Cannot prepare the live system. Try compatibility mode to skip saved changes."

# The live root must not try to mount the persistence or target disk as /
if [ -f /newroot/etc/fstab ]; then
    sed -i 's|^[[:space:]]*[^#[:space:]][^[:space:]]*[[:space:]][[:space:]]*/[[:space:]].*|overlay / overlay defaults 0 0|' \
        /newroot/etc/fstab || rescue "Cannot prepare the live filesystem table."
fi
# Identify the live shell without overwriting a saved machine name.
if [ ! -e "$UPPERDIR/etc/hostname" ] && [ "$(cat /newroot/etc/hostname 2>/dev/null)" = lfs ]; then
    echo zackos-live > /newroot/etc/hostname
    if [ ! -e "$UPPERDIR/etc/hosts" ]; then
        echo "127.0.1.1 zackos-live" >> /newroot/etc/hosts
    fi
fi
touch /newroot/fastboot
mkdir -p /newroot/dev /newroot/proc /newroot/sys /newroot/mnt/cdrom /newroot/mnt/persist
if [ -n "$PERSISTDEV" ]; then
    mount --bind /mnt/persist /newroot/mnt/persist || rescue "Cannot expose saved changes to the live system."
fi
# Installer-only rebuilds carry the checkout in the last initramfs archive.
if [ -d /zackinstaller ]; then
    dst=/newroot/usr/local/lib/zackos-installer
    {
        mkdir -p "$dst" /newroot/usr/local/bin &&
            cp -R /zackinstaller/. "$dst/" &&
            cp /zackinstaller/zackinstall /newroot/usr/local/bin/ &&
            chmod 755 /newroot/usr/local/bin/zackinstall
    } || rescue "Cannot prepare the installer. Check the boot media and available storage."
fi
# The installer copies the original media, including when persistence is enabled.
mkdir -p /newroot/mnt/zackos-base
mount --bind /mnt/squash /newroot/mnt/zackos-base || rescue "Cannot expose the base image to the installer."
mount --bind /mnt/cdrom /newroot/mnt/cdrom || rescue "Cannot expose the boot media to the installer."
if [ -d /mnt/desktop/nix/store ]; then
    mkdir -p /newroot/mnt/zackos-desktop
    mount --bind /mnt/desktop /newroot/mnt/zackos-desktop || rescue "Cannot expose the desktop packages to the installer."
fi
# Replace our own entries when booting the same persistence volume again.
sed -i -e '/^zl[pxb]:/d' -e '/^z[pa]:/d' /newroot/etc/inittab || rescue "Cannot prepare live services."
case "$cmdline" in
    *" zackos.desktop=1 "*)
        if [ -f /mnt/desktop/usr/local/share/zackos-media/profile ]; then
            cat >> /newroot/etc/inittab <<'SERVICES' || rescue "Cannot enable the live desktop."
zlp:2345:wait:/usr/bin/python3 /usr/local/lib/zackos-installer/live/session.py
zlb:2345:respawn:/usr/bin/python3 /usr/local/lib/zackos-installer/live/backend.py
zlx:2345:respawn:/usr/local/lib/zackos-installer/desktop/zackos-display --live
zp:2345:respawn:/usr/local/bin/zackos-power --serve sysvinit
za:2345:respawn:/usr/sbin/acpid -f
SERVICES
        fi ;;
esac
log "Starting ZackOS userspace"
exec switch_root /newroot /sbin/init
