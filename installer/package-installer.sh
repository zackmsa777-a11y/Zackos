#!/bin/sh
# Stage one complete installer payload for both ISO builders.
set -eu
src=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
dst=${1:?installer payload directory}
parent=$(realpath -m -- "$(dirname -- "$dst")")
mkdir -p -- "$parent"
stage=$(mktemp -d -- "$parent/.zackinstaller.XXXXXXXX")
trap 'rm -rf -- "$stage"' EXIT

# The wallpaper is a symlink in the checkout. Follow it here so it still
# works after BusyBox copies the installer out of the initramfs.
(
    cd "$src"
    cp -L --parents -t "$stage" \
        accounts.py core.py zackinstall.py zackinstall providers/*.py live/*.py live/*.css live/*.desktop \
        power/zackos-power boot/installed-init boot/splash-done boot/runit-stage1
    find branding desktop \
        \( -name '.*' -o -name __pycache__ \) -prune -o \
        \( -type f -o -type l \) ! -name '*.py[co]' ! -name '*~' ! -name '*.bak' \
        ! -path branding/render-artwork.py -exec cp -L --parents -t "$stage" -- {} +
)
"$src/boot/build-splash.sh" "$stage/boot/zack-splash"
test -s "$stage/boot/zack-splash"
"$src/oxwm/package.sh" "$stage/desktop/oxwm"
test -s "$stage/desktop/oxwm/oxwm"
"$src/musl/package.sh" "$stage/musl"
find "$stage" -type d -exec chmod 755 {} +
find "$stage" -type f -exec chmod 644 {} +
chmod 755 "$stage/desktop/oxwm/oxwm" "$stage/power/zackos-power" "$stage/zackinstall" "$stage/desktop/zackos-display" "$stage/boot/"*
chmod 755 "$stage/musl/busybox" "$stage/musl/libc.so" "$stage/musl/root/etc/rcS" \
    "$stage/musl/root/usr/share/udhcpc/default.script" "$stage/musl/root/etc/acpi/PWRF/00000080"
# Start with an empty destination. A merge could bring back files we stopped shipping.
mv -T -- "$stage" "$dst"
