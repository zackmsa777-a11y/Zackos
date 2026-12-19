#!/bin/bash
# Exercise the real packaged WM and GTK launcher on a private display and bus.
set -euo pipefail
export payload
payload=$(realpath -e -- "${1:?Usage: oxwm-session.sh STAGED_INSTALLER}")
home=$(mktemp -d)
trap 'rm -rf -- "$home"' EXIT
export HOME="$home" XDG_CONFIG_HOME="$home/.config" XDG_DATA_HOME="$home/.local/share"
export XDG_CURRENT_DESKTOP=oxwm GSETTINGS_BACKEND=memory NO_AT_BRIDGE=1
mkdir -p "$HOME/bin" "$XDG_CONFIG_HOME/oxwm" "$XDG_DATA_HOME/applications"
cp "$payload/desktop/oxwm/config.lua" "$XDG_CONFIG_HOME/oxwm/"
cp "$payload/desktop/oxwm/oxwm-manual.desktop" "$XDG_DATA_HOME/applications/"
export PATH="$HOME/bin:$PATH"
cat > "$HOME/bin/zackos-panel" <<'PANEL'
#!/bin/sh
if [ "$1" = launcher ] && gapplication action org.zackos.Panel launcher 2>/dev/null; then exit 0; fi
exec /usr/bin/python3 "$payload/desktop/panel/main.py" "$@"
PANEL
# An isolated desktop entry and a simple X client stand in for the Nix applications.
cat > "$XDG_DATA_HOME/applications/probe.desktop" <<'APP'
[Desktop Entry]
Type=Application
Name=ZackOSProbe
Exec=kitty
APP
cat > "$HOME/bin/kitty" <<'TERMINAL'
#!/bin/sh
if [ "$*" = "-e man oxwm" ]; then
    test -s "$payload/desktop/oxwm/oxwm.1" && touch "$HOME/manual-opened"
    exit
fi
exec xmessage -title ZackOSTestWindow "Terminal"
TERMINAL
chmod +x "$HOME/bin/"*
timeout 35 xvfb-run -a -s '-screen 0 640x480x24 -nolisten tcp' dbus-run-session -- bash -eu <<'TEST'
"$payload/desktop/oxwm/oxwm" --validate
"$payload/desktop/oxwm/oxwm" &
pid=$!
visible() {
    xdotool search --onlyvisible --name "^$1$" >/dev/null
}
until_ready() {
    for i in {1..100}; do
        if "$@"; then return 0; fi
        kill -0 "$pid"
        sleep .06
    done
    echo "Timed out waiting for $*" >&2
    exit 1
}
gdbus wait --session --timeout=10 org.zackos.Panel
if visible 'ZackOS Panel'; then echo 'Unexpected i3 panel' >&2; exit 1; fi
xdotool key Super_L+F1
until_ready test -f "$HOME/manual-opened"
mv "$HOME/manual-opened" "$HOME/manual-shortcut"
xdotool key Super_L+d
until_ready visible 'ZackOS Applications'
xdotool type --delay 40 'oxwm manual'
xdotool key Return
until_ready test -f "$HOME/manual-opened"
xdotool key Super_L+d
until_ready visible 'ZackOS Applications'
xdotool type --delay 40 zackosprobe
xdotool key Return
until_ready visible ZackOSTestWindow
xdotool key Super_L+shift+r
# OxWM moves windows on hidden tags off screen, keeping them mapped.
first=$(xdotool search --name '^ZackOSTestWindow$')
check_position() {
    xdotool getwindowgeometry --shell "$first" | grep -Eq "^X=$1"
}
until_ready check_position '[0-9]'
xdotool key Super_L+shift+2
until_ready check_position '-'
xdotool key Super_L+2
until_ready check_position '[0-9]'
xdotool key Super_L+Return
two_columns() {
    # Tiling puts the two windows at distinct, nonnegative X coordinates.
    [[ $(xdotool search --name '^ZackOSTestWindow$' getwindowgeometry --shell %@ |
        grep '^X=[0-9]' | sort -u | wc -l) == 2 ]]
}
until_ready two_columns
xdotool key Super_L+shift+e key e
wait "$pid"
TEST
