#!/usr/bin/env bash
# Write a tar stream of the stock i3 Nix closure and its database registration.
set -euo pipefail
usage() {
    printf 'Usage: %s [PROFILE]\n' "${0##*/}"
    echo 'Write a tar archive to stdout using an existing Nix profile or the default i3 packages.'
}

if (( $# > 1 )); then
    usage >&2
    exit 2
fi
if [[ ${1:-} == -h || ${1:-} == --help ]]; then
    usage
    exit 0
fi
src=$(cd "$(dirname "$0")/.." && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
if [[ -n ${1:-} ]]; then
    profile=$(readlink -ev -- "$1")
else
    mapfile -t packages < "$src/desktop/i3-packages"
    nix-env -p "$work/profile" -f '<nixpkgs>' -iA nix runit "${packages[@]}" >&2
    nix-env -p "$work/profile" -f "$src/desktop/panel/runtime.nix" -i >&2
    profile=$(readlink -ev -- "$work/profile")
fi
for name in i3 Xorg xinit xauth dbus-run-session feh zackos-panel lightdm-gtk-greeter kitty zsh fastfetch dmenu_run firefox thunar runit nix-store nix-env; do
    test -x "$profile/bin/$name" || { echo "$name is missing from the desktop profile" >&2; exit 1; }
done
for file in sbin/lightdm bin/unix_chkpwd lib/security/pam_unix.so lib/security/pam_succeed_if.so lib/security/pam_permit.so lib/security/pam_deny.so; do
    test -e "$profile/$file" || { echo "$file is missing from the desktop profile" >&2; exit 1; }
done
gtk=$(nix-build --no-out-link "$src/desktop/gtk-python.nix")
test -x "$gtk/bin/zackos-gtk-python" || { echo "Missing $gtk/bin/zackos-gtk-python" >&2; exit 1; }
meta=usr/local/share/zackos-media
mkdir -p "$work/$meta"
printf '%s\n' "$profile" > "$work/$meta/profile"
ln -s "$gtk/bin/zackos-gtk-python" "$work/$meta/gtk-python"
nix-store --query --requisites "$profile" "$gtk" | LC_ALL=C sort -u > "$work/closure"
for root in "$profile" "$gtk"; do
    grep -Fxq -- "$root" "$work/closure" || { echo "Desktop closure is missing $root" >&2; exit 1; }
done
mapfile -t paths < "$work/closure"
nix-store --dump-db "${paths[@]}" > "$work/$meta/registration"
test -s "$work/$meta/registration" || { echo "Empty Nix desktop registration" >&2; exit 1; }
sed 's|^/||' "$work/closure" > "$work/files"
chmod 755 "$work/$meta"
chmod 644 "$work/$meta/profile" "$work/$meta/registration"
# Normalize only generated metadata, leaving Nix store timestamps untouched.
touch -h -d "@${SOURCE_DATE_EPOCH:-1}" "$work/$meta" "$work/$meta/"*
LC_ALL=C tar --sort=name --owner=0 --group=0 --numeric-owner --format=posix \
    --pax-option=delete=atime,delete=ctime,exthdr.name=%d/PaxHeaders/%f \
    -cf - -C / -T "$work/files" -C "$work" "$meta"
