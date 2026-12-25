#!/usr/bin/env bash
# The same bundle can come from CI or a local build. Check the version in
# the bzImage too, since the ISO itself always calls this file "vmlinuz".
set -euo pipefail
root=${1:?Usage: check-kernel.sh extracted-root}
here=$(cd "$(dirname "$0")" && pwd)
read -r _ archive < "$here/../../system/kernel/linux.sha256"
version=${archive#linux-}
version=${version%.tar.xz}
images=("$root"/boot/vmlinuz-*)
image=$root/boot/vmlinuz-$version-lfs-12.4
if [[ ${#images[@]} != 1 || ${images[0]} != "$image" || ! -f $image || -L $image ||
        ! -s $root/usr/lib/modules/$version/modules.dep ||
        ! -s $root/boot/config-$version-lfs-12.4 || ! -s $root/boot/System.map-$version ]] ||
        ! LC_ALL=C file -b "$image" | grep -Fq "version $version "; then
    echo "Expected Linux $version and matching kernel files." >&2
    exit 1
fi
printf '%s\n' "$version"
