# ZackOS Installer

[Download and verify the ISO](../../README.md#get-the-iso) or
[build it from this checkout](#build-the-graphical-iso). This guide describes
the current source tree. Released images may have different desktop defaults.

In GRUB, choose **Try or install ZackOS** to start i3 as `live`. Select
**Try ZackOS** to explore and **Apps → Install ZackOS** to return.
For [text setup](#text-installer), choose **Text installer**, log in as
`root` with the live password `zackos` and run `zackinstall`.

## Install and boot i3 in QEMU

Install `qemu-system-x86_64` and `qemu-img`. Run the launcher from
`patches/zackos-installer/` with your ISO path.

| Goal | Command |
| --- | --- |
| Try a temporary 24 GiB disk | `./qemu-i3.sh --try ZackOS-i3.iso` |
| Install to a saved disk | `./qemu-i3.sh zackos.qcow2 ZackOS-i3.iso` |
| Start the saved disk later | `./qemu-i3.sh zackos.qcow2` |

With `--try`, installations survive guest restarts. **Closing QEMU discards
the temporary disk.** For a saved installation, pick a fresh filename.
Existing images are writable. The launcher uses `qemu-img` to create
missing disks and boots the ISO once.

QEMU uses BIOS, two virtual CPUs, 4 GiB RAM, VirtIO graphics and KVM with a
TCG fallback. For 3D on Linux with OpenGL, GTK and VirGL, run
`ZACKOS_QEMU_3D=1 ./qemu-i3.sh zackos.qcow2`.

**VirtualBox** users can choose Linux (64-bit), a 24 GiB SATA disk and
VMSVGA graphics with 64 MiB video memory. Leave 3D off and attach the ISO.
Keep the same firmware mode (BIOS or UEFI) after installation. Disable
Secure Boot because the EFI loader is unsigned.

## Install from the live session

**Installation erases every partition on the selected disk.** Back up files
you need first. Setup copies the original read-only image, so save live files
separately even if you use persistence.

1. Click **Install ZackOS** (**Choose a disk** on v5.11) and choose a
   disk, desktop and init system.
   The i3 ISO supports offline installation of i3 with either init system
   and **Console only** with **SysVinit**. Plasma and the console with
   runit need internet access for Nix packages.
2. Enter a computer name, username and passwords for your account and root.
   Click **Review**.
3. Verify the disk model, size and path. Tick **Erase all data** for that
   device and click **Install ZackOS**.
4. When setup finishes, restart from disk. **Stay in live session** cancels
   the restart and returns to the desktop. On rebuilt images, **Esc** stops
   the 20-second countdown with the result still visible. Sign in to i3 or
   Plasma at LightDM with your new account.

On rebuilt images, choose an unused username of up to 32 characters.
Start with a lowercase letter or underscore. Lowercase letters, numbers,
underscores and hyphens are accepted. The computer name can contain up to
64 characters, with up to 63 per dot-separated label. Each password must
be nonblank and fit in 511 UTF-8 bytes.

If no disk appears, attach an unused writable disk and choose **Refresh**.
Setup excludes mounted disks, live media and disks with a `ZACKPERSIST`
volume. It rechecks the device before partitioning. If you close the window,
the installation continues. Reopen it from **Apps** to see progress and logs.

Live changes stay in RAM unless an ext4 volume labeled `ZACKPERSIST` has
a regular `persistence.conf` file at its root. **Compatibility (no persistence)**
boots a text session without that volume. This option requires a rebuilt
ISO. The original v5.11 compatibility entry still uses persistence.

### Text installer

Choose **Text installer** in GRUB and sign in as `root` with the live
password `zackos`. Run `zackinstall`.

Press **Enter** at the profile prompts to accept glibc, Nix,
runit, GRUB and i3. For Plasma, choose `plasma-x11` and create a regular
user when prompted. For an offline console, choose `sysvinit` and `none`.
Enter a listed name or number. On rebuilt images, type `back` at a menu
or the erase prompt to change a previous choice. On v5.11, restart
`zackinstall` to change earlier choices. Press **Ctrl+C** to cancel before
setup starts.

Choose a disk by number. Check its path and size before confirming the wipe,
then set the hostname and passwords. To stay in the live session after
installing i3, start setup with `zackinstall --no-reboot`.

## Desktop and system settings

### Using i3

Click **Apps** or press **Super + D**. Search by name, command or keyword.
Try `browser` to find Firefox. Use **↑** and **↓** to select a result and
**Enter** to open it. **Esc** or a click outside closes the launcher.

Click a workspace to switch to it. Scroll over the list to reveal more.
Each display has a panel with a clock. Wider panels show workspace names,
CPU history, memory usage and the date. Hover over the clock for the full
date or a shortened title for the full window name. Animations follow GTK’s
`gtk-enable-animations` setting.

| Shortcut | Action |
| --- | --- |
| Super + Enter | Open Kitty with Zsh |
| Super + Shift + D | Run a command with dmenu |
| Super + B | Open Firefox |
| Super + F2 | Open Thunar |
| Super + 1–5 | Switch to Desk, Web, Code, Files or Media |
| Super + Shift + 1–5 | Move the focused window to that workspace |
| Super + arrow key | Focus a nearby window |
| Super + R | Resize with arrow keys, then press Enter or Esc |
| Super + F | Toggle full screen |
| Super + Shift + Q | Close the focused window |
| Super + Shift + E | Open the power menu |

In the power menu, press **R** to restart, **P** to power off or **Esc**
to cancel. **E** logs out of an installed desktop or reloads a live session.
**L** is available on installed systems with an i3lock PAM configuration.
Edit `~/.config/i3/config` and press **Super + Shift + C** to reload i3.

### KDE Plasma X11

**ZackOS Orbit** includes a ringed planet wallpaper and floating top panel
with **Apps**, a desktop switcher and a clock. The dock pins Dolphin,
Konsole and System Settings and moves aside for windows. Customize panels
in Edit Mode or use **System Settings → Colors & Themes → Global Theme**.

### Terminal settings

Kitty and Konsole start Zsh. Type a command prefix and press **↑** or **↓**
to search history. Brackets in the prompt show a nonzero exit status.

Fastfetch chooses a summary when the shell starts. At 68 columns by 18 rows
or larger it shows the folded Z and full summary. Smaller windows with at
least 40 columns and 9 rows show OS, kernel, memory and uptime. Below either
minimum you get the prompt immediately. Run `fastfetch` for the full summary.

Personal settings live in `~/.config/kitty/kitty.conf`, `~/.zshrc` and
`~/.config/fastfetch/config.jsonc`. Zsh saves history in `~/.local/state/zsh/history`
by default. Konsole uses the **ZackOS Orbit** profile.

### Download tools and administrator access

All profiles include curl and GNU Wget. The installer adds your account to
`wheel`. Use your **login password** with `sudo -v` and your **root password**
with `su -`. Run `passwd` to change your own password.

For **v5.10 VirtualBox** installations, download `ZackOS-system-tools.iso`
and its `.sha256` file from [v5.11](https://github.com/zackmsa777-a11y/Zackos/releases/tag/v5.11-system-tools).
Run `sha256sum -c ZackOS-system-tools.iso.sha256` in the download directory.
After it prints `OK`, attach the ISO and boot the installed disk. Press
**Host + F1** (usually **Right Ctrl + F1**) and log in as `root` with the
installed root password.

```sh
mkdir -p /mnt/zacktools
mount -o ro /dev/sr0 /mnt/zacktools
python3 /mnt/zacktools/install.py
umount /mnt/zacktools
exit
```

Return with **Host + F7**. As your regular user, run `sudo -v`, then
`sudo id -u`. Success prints `0`. The disc preserves accounts and existing
sudoers policy and restores loopback networking on stock runit installations.

### Power and boot

Use `zackos-power poweroff` or `zackos-power reboot` from the installed
desktop account. The VM’s ACPI power button also requests a clean shutdown.
On runit, root can schedule a restart with `shutdown -r +10` and cancel it
with `shutdown -c`. Check the schedule with `zackos-power status`.

The live ISO runs SysVinit. Setup creates an MBR disk for BIOS or GPT with
a 260 MiB EFI System Partition for UEFI. GRUB finds the filesystem by UUID,
then Linux mounts the root partition by PARTUUID without an initramfs.
A serial console runs at 115200 baud. When `sulogin` is available, GRUB
also offers **Recovery shell** on the local display.
QEMU’s legacy VMware SVGA II adapter uses the firmware framebuffer.
VirtualBox VMSVGA uses the native driver.

## Build the graphical ISO

Run these commands from `patches/zackos-installer/` on x86-64 Linux.

### Refresh the installer and desktop

For UI changes, start with the [original v5.11 ISO](../../README.md#get-the-iso).
This build runs without root or a network connection once the dependencies
are installed. On Debian and Ubuntu, install `xorriso`, `libarchive-tools`,
`build-essential`, `pkg-config`, `libdrm-dev`, `libpng-dev` and `zlib1g-dev`.

```sh
./refresh-iso.sh ZackOS-i3.iso ZackOS-dev.iso
```

The script verifies the input checksum and requires a new output path.
It rebuilds the installer, live init, desktop defaults, boot splash and
GRUB artwork. It reuses the kernel, base system and offline Nix packages.
The output targets x86-64 BIOS and UEFI. It omits the original Apple
HFS+ hybrid layout. Use the full build for kernel, system tool or package changes.

### Rebuild the kernel and base system

Install the [image build dependencies](../../.github/workflows/vm-image.yml)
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

### Check the VM

With QEMU 6.1 or later, `qemu-img` and Python’s Pillow installed, check that the installer opens
offline as `live` and leaves a blank VM disk untouched. The check waits
for the welcome page to render before saving a screenshot.

```sh
python3 test-live-installer.py ZackOS-dev.iso --screenshot installer.png
```

To check installation, sign-in and restart on a **temporary** VM disk,
run the following command. It opens the GTK installer and submits an i3
installation as the live user through the installer service. It checks
the selected init system on both boots and captures the installer, sign-in,
launcher and Kitty. The installer has 90 minutes with TCG and 15 minutes
with KVM. Use `--install-timeout SECONDS` to override the limit.
For UEFI, install OVMF and replace `bios` with `uefi`. Add `--offline` to
remove the QEMU network adapter throughout the test. The curl and Wget
checks use an HTTP server on the guest’s loopback interface.

```sh
python3 test-vm-install.py ZackOS-dev.iso qemu virtio bios --accel tcg --output screenshots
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
the desktop, login and GRUB artwork. Use Inkscape and ImageMagick to
rebuild the Linux splash image. `boot/splash.c` draws the animation.

```sh
inkscape branding/zackos.svg -o /tmp/zackos-logo.png
convert /tmp/zackos-logo.png -resize 440x -background '#10191c' -gravity center \
  -extent 800x600 -alpha remove -alpha off -strip PNG24:branding/splash.png
```
