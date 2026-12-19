#!/usr/bin/env bash
# Run on a stock ZackOS i3 build machine, or feed its export to tar2sqfs on another host.
set -euo pipefail
usage() {
    printf 'Usage: %s OUTPUT.img [PROFILE]\n' "${0##*/}"
    echo 'Create a new desktop image using an existing Nix profile or the default i3 packages.'
}

out=${1:-}
if [[ $out == -h || $out == --help ]]; then
    (( $# == 1 )) || { usage >&2; exit 2; }
    usage
    exit 0
fi
if (( $# > 2 )) || [[ -z $out || ${2:-} == -h || ${2:-} == --help ]]; then
    usage >&2
    exit 2
fi
if [[ $out == */ ]]; then
    echo "Output must be a file path without a trailing slash: $out" >&2
    usage >&2
    exit 2
fi
[[ $out == /* ]] || out=$PWD/$out
if [[ -e $out || -L $out ]]; then
    echo "Refusing to overwrite $out" >&2
    exit 1
fi
src=$(cd "$(dirname "$0")" && pwd)
work=$(mktemp -d "$(dirname "$out")/.desktop-XXXXXX")
trap 'rm -rf "$work"' EXIT
if ! "$src/export-desktop.sh" "${2:-}" |
    SOURCE_DATE_EPOCH=${SOURCE_DATE_EPOCH:-1} tar2sqfs -q -s -c gzip -X level=5 -j 4 "$work/desktop.img"; then
    status=("${PIPESTATUS[@]}")
    printf 'Desktop build failed (export-desktop.sh exit %d, tar2sqfs exit %d)\n' "${status[@]}" >&2
    exit "$(( status[1] ? status[1] : status[0] ))"
fi
test -s "$work/desktop.img" || { echo "tar2sqfs produced no desktop image" >&2; exit 1; }
# Publish atomically without replacing another build that finished first.
ln -T "$work/desktop.img" "$out"
