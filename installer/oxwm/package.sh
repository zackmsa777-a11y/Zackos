#!/usr/bin/env bash
# Build OxWM here so the installer works with the network cable unplugged.
set -euo pipefail
umask 022
here=$(cd -- "$(dirname -- "$0")" && pwd)
out=${1:?Usage: package.sh --fetch | output-directory}
cache=${ZACKOS_OXWM_CACHE:-${XDG_CACHE_HOME:-$HOME/.cache}/zackos/oxwm}
mkdir -p -- "$cache"
cache=$(realpath -- "$cache")
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT

fetch() {
    local path="$cache/$1" digest=$2 url=$3
    if [[ ! -f $path ]]; then
        if [[ ${ZACKOS_OFFLINE:-0} == 1 ]]; then
            echo "Missing $path. Run installer/oxwm/package.sh --fetch before building offline." >&2
            exit 1
        fi
        curl --proto '=https' --fail --retry 3 -LsS "$url" -o "$work/$1"
        echo "$digest  $work/$1" | sha256sum --check --quiet
        mv -- "$work/$1" "$path"
    fi
    echo "$digest  $path" | sha256sum --check --quiet
}

# v0.14.0, pinned to the commit behind the tag.
fetch oxwm-0.14.0.tar.gz c53045ec5355ef12fcdc443b8753c4f92ab2ee255ee20da9cc5cf3ab4d49f2e1 \
    https://codeload.github.com/tonybanters/oxwm/tar.gz/887a05ca5a9cd1588709c05cfcfc741a2fe41144
fetch lua-5.4.8.tar.gz 4f18ddae154e793e46eeab727c59ef1c0c0c2b744e7b94219710d76f530629ae \
    https://www.lua.org/ftp/lua-5.4.8.tar.gz
zig="zig-x86_64-linux-0.17.1"
if [[ $(zig version 2>/dev/null || true) != 0.17.1 ]]; then
    fetch "$zig.tar.xz" 3581863e3cbcfd0fce0efc682ce7e9e93da96668a977791d356a26d2a7e9b17a \
        "https://ziglang.org/download/0.17.1/$zig.tar.xz"
    if [[ $out != --fetch ]]; then
        tar -xJf "$cache/$zig.tar.xz" -C "$work"
        export PATH="$work/$zig:$PATH"
    fi
fi
[[ $out != --fetch ]] || exit 0

pkg-config --exists --print-errors x11 xft xinerama freetype2 fontconfig
mkdir -p -- "$out"
out=$(realpath -- "$out")
src="$work/oxwm-0.14.0"
mkdir "$src"
tar -xzf "$cache/oxwm-0.14.0.tar.gz" --strip-components=1 -C "$src" --exclude='*/images'
# Zig looks up Lua by this hash. Match the directory in upstream's build.zig.zon.nix.
lua="$src/deps/N-V-__8AAKEzFAAA695b9LXBhUSVK5MAV_VKSm1mEj3Acbze"
mkdir -p "$lua"
tar -xzf "$cache/lua-5.4.8.tar.gz" --strip-components=1 -C "$lua"
install -m755 "$here/build.sh" "$src/build-zackos.sh"
# Pack the sources before Zig fills the tree with build output.
tar -C "$work" --sort=name --mtime=@0 --owner=0 --group=0 --numeric-owner \
    -cJf "$out/source.tar.xz" oxwm-0.14.0
cd "$src"
if [[ ${2:-} == --musl ]]; then
    ./build-zackos.sh -Dtarget=x86_64-linux-musl
    readelf -l zig-out/bin/oxwm | grep -F '/lib/ld-musl-x86_64.so.1'
    install -m755 zig-out/bin/oxwm "$out/oxwm"
    exit 0
fi
./build-zackos.sh
install -m755 zig-out/bin/oxwm "$out/oxwm"
# Our shortcuts differ from upstream's. Keep their manual in the source archive.
install -m644 LICENSE templates/oxwm.lua "$out/"
sed -n '/^\* Copyright (C) .*Lua.org/,/^\*\*\*\*/p' "$lua/src/lua.h" > "$out/LICENSE.lua"
test -s "$out/LICENSE.lua"
"$out/oxwm" --validate "$here/../desktop/oxwm/config.lua"
