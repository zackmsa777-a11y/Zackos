#!/bin/sh
# Run in the unpacked source directory with Zig 0.17.1 and the X11 development libraries.
set -eu
zig build --system "$PWD/deps" -Dcpu=baseline -Doptimize=ReleaseSmall -Dno_gestures=true "$@"
strip --strip-unneeded zig-out/bin/oxwm
# Never ship a build host's library search path to ZackOS.
if readelf -d zig-out/bin/oxwm | grep -Eq 'RPATH|RUNPATH'; then
    patchelf --remove-rpath zig-out/bin/oxwm
fi
