# Build and test ZackOS

Use x86-64 Linux. From the repository root, run `cd installer` before the commands below. The [base system](../base/) scripts are only needed to rebuild Linux From Scratch.

## Run the local checks

Install the [test dependencies](../.github/workflows/desktop-checks.yml) for GTK, Xvfb, i3, QEMU and the boot splash. Node.js enables the offline Plasma layout tests. Run the power checks separately because their filename uses a hyphen.

```sh
/usr/bin/python3 tests/test-power.py
xvfb-run -a -s '-screen 0 800x600x24' /usr/bin/python3 -m unittest discover -v -s tests
```

## Refresh the installer and desktop

Download the [original v5.11 ISO parts](https://github.com/zackmsa777-a11y/Zackos/releases/tag/v5.11-system-tools) with their two checksum files. Join and verify them using the [same commands as v5.12](https://github.com/zackmsa777-a11y/Zackos/blob/v5.12-orbit/README.md#get-the-iso) in a separate, empty directory. The refresh script accepts only the v5.11 image with SHA-256 `28c57229d7ef9fa854c5b233a4ff74d467b2a805e46b4c05f6ef8e8d38a0295e`.

Copy that image into `installer/` as `ZackOS-i3.iso` or pass its absolute path to the script below.
The refresh runs as an ordinary user. On Debian and Ubuntu, install the build tools first.

```sh
sudo apt-get install xorriso libarchive-tools build-essential python3 pkg-config libdrm-dev libpng-dev zlib1g-dev \
    libx11-dev libxinerama-dev libxft-dev libfontconfig-dev libfreetype-dev patchelf xz-utils curl \
    squashfs-tools squashfs-tools-ng linux-libc-dev bzip2 file bc bison flex libelf-dev libssl-dev kmod
./boot/build-kernel.sh --fetch
./musl/package.sh --fetch
./musl/build-desktop.py --fetch
./oxwm/package.sh --fetch
ZACKOS_OFFLINE=1 ./refresh-iso.sh ZackOS-i3.iso ZackOS-Classic-6.18.71.iso
```

The first build compiles [Linux 6.18.71 LTS](../system/kernel/linux.sha256).
For repeated builds you can build the kernel once and point the refresh
script at the resulting archive. Use a fresh output path each time.

```sh
ZACKOS_OFFLINE=1 ./boot/build-kernel.sh zackos-kernel.tar.gz
ZACKOS_OFFLINE=1 ZACKOS_KERNEL_BUNDLE="$PWD/zackos-kernel.tar.gz" \
    ./refresh-iso.sh ZackOS-i3.iso ZackOS-dev.iso
```

Use `JOBS` to limit parallel compilation. The kernel and musl packagers
check source hashes on every build. Use `ZACKOS_KERNEL_CACHE` and
`ZACKOS_MUSL_CACHE` to override their cache directories.
The [musl packager](../installer/musl/package.sh) builds musl 1.2.6, BusyBox
1.38.0 and runit 2.3.1 in a temporary directory. The live image includes their
sources and build recipe under `/usr/local/lib/zackos-installer/musl/source/`.

The [desktop builder](../installer/musl/build-desktop.py) needs Python 3.12
or later. It checks the x86-64 package hashes in [musl/desktop](../installer/musl/desktop)
and caches about 1 GiB under `$XDG_CACHE_HOME/zackos/musl-desktop/v3.25`
(default `~/.cache`). Set `ZACKOS_MUSL_DESKTOP_CACHE` to change the directory.
The [package lists and update instructions](../installer/musl/desktop/README.md) are next to the hashes.
The two archives under `/musl` stay on the ISO. Only the checksums and the
musl build of OxWM travel in the initramfs. The installer verifies each
selected archive before partitioning.

The OxWM fetch step caches the [pinned OxWM 0.14.0 sources](https://github.com/tonybanters/oxwm/tree/887a05ca5a9cd1588709c05cfcfc741a2fe41144),
Lua 5.4.8 and, if missing, Zig 0.17.1. The [packager](../installer/oxwm/package.sh)
checks their SHA-256 hashes on every run. Set `ZACKOS_OXWM_CACHE` to reuse an
absolute cache path. Without `ZACKOS_OFFLINE=1` the first build fetches any
missing archives automatically. The installer itself needs no network to
install OxWM. The first Zig build can take several minutes.

To check the staged installer without building an ISO, use a new directory
and the [desktop test dependencies](../.github/workflows/desktop-checks.yml).

```sh
./package-installer.sh /tmp/zackinstaller
./tests/oxwm-session.sh /tmp/zackinstaller
```

OxWM uses the base system’s X11 libraries and the same offline applications
as i3. The build disables optional touchpad gestures. The ISO includes
the source and build script in `/usr/local/lib/zackos-installer/desktop/oxwm/source.tar.xz`.
With Zig 0.17.1 on your path, extract it, enter `oxwm-0.14.0` and run
`./build-zackos.sh` to reproduce `zig-out/bin/oxwm`.

The script verifies the input checksum and requires a new output path.
It rebuilds the installer, live init, desktop defaults, boot splash and
GRUB artwork. It replaces the old kernel and modules in the compressed
root and checks the installed kernel against the live boot image.
It keeps the base userspace and offline Nix packages.
The output targets x86-64 BIOS and UEFI. It omits the original Apple
HFS+ hybrid layout. Use the full build for system tool or package changes.

## Rebuild the kernel and base system

Install the [image build dependencies](../.github/workflows/vm-image.yml)
and join the seven [v5.8 ISO parts](https://github.com/zackmsa777-a11y/Zackos/releases/tag/v5.8-i3-live-installer)
in order as `v58.iso`. Use a new output filename. The remaster script checks
the base checksum, reuses its offline desktop packages and builds one kernel
for the ISO and installed system. Building needs network access for sources
and root privileges to preserve ownership and device nodes.

```sh
sudo ./remaster-iso.sh v58.iso ZackOS-dev.iso
```

The full build uses Zstandard level 9 by default. Set
`ZACKOS_ZSTD_LEVEL=12` to use the previous compression level.

To refresh desktop packages, install Nix with a `nixpkgs` channel and
`tar2sqfs` from squashfs-tools-ng. Use fresh paths for both outputs.

```sh
./live/build-desktop.sh desktop.img
sudo ./remaster-iso.sh v58.iso ZackOS-custom.iso desktop.img
```

To reuse a stock i3 installation, pass `/nix/var/nix/profiles/default` as
the second argument to `build-desktop.sh`. For a separate packaging host,
run `./live/export-desktop.sh > desktop.tar` on the Nix machine. Copy the
archive only after that command succeeds, then use
`SOURCE_DATE_EPOCH=1 tar2sqfs -q -s -c gzip -X level=5 -j 4 desktop.img < desktop.tar` on the host.

With a v5.7 base, the remaster script builds a fresh desktop by default.
Pass `--console-only` as its third argument for a smaller text installer.
For a full base rebuild, set `ZACKOS_DESKTOP_IMAGE` to the absolute desktop
image path when running `build_installer_iso.sh`.

## Check the VM

[The v5.12 release checks](v5.12.md) cover both BIOS and UEFI. The [full VM workflow](../.github/workflows/vm-checks.yml) also covers additional graphics adapters and VirtualBox.

With QEMU 6.1 or later, `qemu-img` and Python’s Pillow installed, check that the installer opens
offline as `live` and leaves a blank VM disk untouched. The check waits
for the welcome page to render before saving a screenshot. Add
`--small-screen` to verify that the installer fits below the panel at
640×480.

```sh
python3 test-live-installer.py ZackOS-dev.iso --screenshot installer.png
```

To check installation, sign-in and restart on a **temporary** VM disk,
run one of the following commands. The test opens the GTK installer and submits
the selected profile as the live user through the installer service. It checks
the selected init system on both boots and captures the installer, sign-in,
desktop, Applications menu, Kitty prompt and a manual Fastfetch run.
The installer has 90 minutes with TCG and 15 minutes
with KVM. Use `--install-timeout SECONDS` to override the limit.
For UEFI, install OVMF and replace `bios` with `uefi`. With VirtIO graphics,
`--move-to-sata` checks the installed disk on a separate Q35 motherboard
with a SATA controller and its own firmware settings. Add `--offline` to
remove the QEMU network adapter throughout the test. The curl and Wget
checks use an HTTP server on the guest’s loopback interface.

```sh
python3 test-vm-install.py ZackOS-dev.iso qemu virtio bios --accel tcg --output screenshots
python3 test-vm-install.py ZackOS-dev.iso qemu virtio uefi --accel tcg --offline \
    --desktop oxwm --move-to-sata --output oxwm-screens
python3 test-vm-install.py ZackOS-dev.iso qemu vmware bios --accel tcg \
    --libc musl --shutdown acpi --output musl-screens
python3 test-vm-install.py ZackOS-dev.iso qemu vmware bios --accel tcg --offline \
    --libc musl --desktop oxwm --output musl-oxwm
python3 test-vm-install.py ZackOS-dev.iso qemu virtio uefi --accel tcg --offline \
    --libc musl --init runit --desktop plasma-wayland --output musl-plasma
```

The musl test uses the installed serial console. It verifies both accounts,
the musl loader, kernel checksum, reboot, a saved home file and poweroff.
It checks DHCP when the guest has a network adapter. The musl test defaults
to the small console with BusyBox init. Pass `--init runit` to check PID 1
and supervised services before and after reboot. Use `--desktop i3`, `--desktop oxwm` or
`--desktop plasma-wayland` to sign in through the graphical greeter.

To check the Plasma X11 profile, give the guest internet access to
`cache.nixos.org`. This test installs Plasma on another disposable disk
and checks the panel, wallpaper, menu and Konsole after sign-in.
It allows two hours for installation under TCG and 15 minutes with KVM.
Use `--install-timeout SECONDS` for a slower connection.

```sh
python3 test-plasma-install.py ZackOS-dev.iso runit --accel tcg --output plasma-screens
```

For a powered-off BIOS i3 disk in qcow2 format, install Python’s `pexpect`,
substitute your username and enter the installed root password when prompted.
The test uses a disposable snapshot to check
authentication, the panel, launcher, Kitty, Zsh, Firefox, Thunar and logout.
Add `--first-boot` to check that the installer’s handoff marker is absent.

```sh
python3 test-i3-boot.py zackos.qcow2 --user zack
```

## Boot artwork

Edit `branding/zackos.svg` to change the logo installed at
`/usr/share/pixmaps/zackos.svg`. With Pillow, NumPy, Inkscape and DejaVu
Sans Mono installed, run `python3 branding/render-artwork.py` to regenerate
the account icon, optional Orbit wallpaper and GRUB artwork. The Classic
boot menu uses `branding/grub/theme.txt`. The installed boot splash draws
one small static wordmark. Use Inkscape and ImageMagick to rebuild it.

```sh
inkscape branding/zackos.svg -o /tmp/zackos-logo.png
convert /tmp/zackos-logo.png -resize 440x -background '#10191c' -gravity center \
  -extent 800x600 -alpha remove -alpha off -strip PNG24:branding/splash.png
```
