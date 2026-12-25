#!/usr/bin/env bash
# The live desktop needs glibc. Build a second userspace for a musl install.
set -euo pipefail
umask 022
here=$(cd "$(dirname "$0")" && pwd)
out=${1:?Usage: package.sh --fetch | output-directory}
cache=${ZACKOS_MUSL_CACHE:-${XDG_CACHE_HOME:-$HOME/.cache}/zackos/musl}
mkdir -p -- "$cache"
cache=$(realpath "$cache")
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT

fetch() {
    local name=$1 sha=$2 url=$3
    if [[ ! -f $cache/$name ]]; then
        if [[ ${ZACKOS_OFFLINE:-0} == 1 ]]; then
            echo "Missing $name. Run installer/musl/package.sh --fetch first." >&2
            exit 1
        fi
        curl --proto '=https' --retry 3 -fsSL "$url/$name" -o "$work/$name"
        echo "$sha  $work/$name" | sha256sum -c --quiet
        mv -- "$work/$name" "$cache/"
    fi
    echo "$sha  $cache/$name" | sha256sum -c --quiet
}

musl="musl-1.2.6"
busybox="busybox-1.38.0"
runit="runit-2.3.1"
fetch "$musl.tar.gz" d585fd3b613c66151fc3249e8ed44f77020cb5e6c1e635a616d3f9f82460512a \
    https://distfiles.alpinelinux.org/distfiles/edge
fetch "$busybox.tar.bz2" 34f9ea6ff8636f2c9241153b9114eefa9e65674a45318ae1ef95bb5f31c53bb2 \
    https://busybox.net/downloads
fetch "$runit.tar.gz" 634f23c8c4d1d440043be0fe928ddf904626289e97bfe7c5826e93aaf2cc6fe9 \
    https://smarden.org/runit
[[ $out != --fetch ]] || exit 0
mkdir -p "$out/source"
out=$(realpath "$out")
jobs=${JOBS:-$(nproc)}
export SOURCE_DATE_EPOCH=1778630400 TZ=UTC
cd "$work"
tar -xf "$cache/$musl.tar.gz"
tar -xf "$cache/$busybox.tar.bz2"
tar -xf "$cache/$runit.tar.gz"
cd "$musl"
./configure --prefix="$work/toolchain" --syslibdir=/lib --enable-wrapper=gcc
make -j"$jobs"
# A full 'make install' would put a loader in the build machine's /lib.
make install-headers install-tools
cp -a lib "$work/toolchain/"
asm=/usr/include/$(gcc -dumpmachine)/asm
[[ -d $asm ]] || asm=/usr/include/asm
ln -s /usr/include/linux /usr/include/asm-generic "$asm" "$work/toolchain/include/"
install -m755 lib/libc.so "$out/libc.so"
install -m644 COPYRIGHT "$out/COPYRIGHT.musl"

cd "$work/admin/$runit/src"
# The build runs its own probes. Static tools also work on the bare console.
printf '%s -O2 -Wall -std=gnu11\n' "$work/toolchain/bin/musl-gcc" > conf-cc
printf '%s -static -s\n' "$work/toolchain/bin/musl-gcc" > conf-ld
make -j1
mkdir -p "$out/runit/bin"
install -m755 runit runit-init runsv runsvdir sv svlogd chpst "$out/runit/bin/"
install -m644 ../package/COPYING "$out/runit/LICENSE"
install -m644 "$here"/runit/* "$out/runit/"
install -m644 "$cache/$runit.tar.gz" "$out/source/"
cp -R "$here/runit" "$out/source/"

cd "$work/$busybox"
make defconfig >/dev/null
# Keep upstream's string and size defaults. Only ship the selected applets.
awk '
    NR==FNR {for (i=1;i<=NF;i++) want["CONFIG_"$i]=1; next}
    /^CONFIG_FEATURE_DEFAULT_PASSWD_ALGO=/ {print "CONFIG_FEATURE_DEFAULT_PASSWD_ALGO=\"sha512\""; next}
    /^CONFIG_.*=y$/ || /^# CONFIG_.* is not set$/ {
        k = ($1=="#" ? $2 : $1)
        sub("=y$", "", k)
        print (k in want ? k"=y" : "# "k" is not set")
        next
    }
    {print}
' "$here/busybox.features" .config > .config.new
mv .config.new .config
make oldconfig </dev/null >/dev/null
make -j"$jobs" CC="$work/toolchain/bin/musl-gcc" HOSTCC=gcc
readelf -l busybox | grep -F 'interpreter: /lib/ld-musl-x86_64.so.1]'
install -m755 busybox "$out/"
install -m644 LICENSE "$out/LICENSE.busybox"
install -m644 "$cache/$musl.tar.gz" "$cache/$busybox.tar.bz2" "$here/busybox.features" "$here/package.sh" "$out/source/"
cp -R "$here/root" "$out/source/"
cp -R "$here/root" "$out/"
cd "$out"
./libc.so ./busybox --list > applets
for app in init sh login getty mount udhcpc ip killall5; do grep -qx "$app" applets; done
sha256sum busybox libc.so applets COPYRIGHT.musl LICENSE.busybox > SHA256SUMS
find root runit -type f -exec sha256sum {} + | sort >> SHA256SUMS
