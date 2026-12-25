# Packages for the Classic musl desktops

The `.world` files list the requested packages. Each `.sha256` file pins
the corresponding dependencies by repository, architecture, version and
digest. The build reads only the pins. Changing a world file alone leaves
the ISO unchanged.

| Set | Use |
| --- | --- |
| [common](common.world) | Xorg, LightDM, i3, the ZackOS panel runtime, apps, drivers and fonts |
| [plasma](plasma.world) | Additional KDE Plasma, Wayland, SDDM and Qt packages |
| [oxwm-dev](oxwm-dev.world) | Headers and libraries for the Zig cross-build, used on the build host only |

[build-desktop.py](../build-desktop.py) reads packages from the x86-64
[Alpine v3.25 repositories](https://dl-cdn.alpinelinux.org/alpine/v3.25/).
The installer supplies its own musl, BusyBox, accounts, init, kernel and
desktop settings. It runs no package scripts. See
[the ISO build guide](../../../docs/build.md#refresh-the-installer-and-desktop)
to populate the cache and build offline.

## Refreshing packages

Use a clean x86-64 Alpine build environment with the release's trusted keys
and only its main and community repositories enabled. Update the indexes
and resolve all three sets together before replacing any pins.

```sh
apk update
apk fetch --recursive --simulate --url $(cat common.world) > common.urls
apk fetch --recursive --simulate --url $(cat common.world plasma.world) > combined.urls
apk fetch --recursive --simulate --url $(cat oxwm-dev.world) > oxwm-dev.urls
```

Check that the combined set contains every package in the common set.
Put only the additional files into the Plasma list. Exclude `musl`,
`busybox`, `busybox-binsh` and `ssl_client` from the archives. Verify
downloaded files with `apk verify` before recording SHA-256 digests.
Keep paths relative to the release directory, including `main/x86_64/`
or `community/x86_64/`. Review new service users, install triggers and
privileged files in the corresponding packages. The installer sets
permissions for a small list of helpers in
[musl_desktop.py](../../providers/musl_desktop.py).

Rebuild with an empty cache. Check a normal login, the Applications menu,
a terminal, sudo and shutdown for each desktop on an offline VM.
