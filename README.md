# ZackOS

ZackOS is an x86-64 Linux distribution built on [Linux From Scratch 12.4](https://www.linuxfromscratch.org/lfs/view/12.4/). The live ISO boots into i3 and includes a graphical installer. The default i3 installation works offline. KDE Plasma X11 and a text console are also available.

[Download ZackOS](https://github.com/zackmsa777-a11y/Zackos/releases/latest) · [Installation guide](patches/zackos-installer/README.md) · [All releases](https://github.com/zackmsa777-a11y/Zackos/releases)

## Get the ISO

For [v5.11](https://github.com/zackmsa777-a11y/Zackos/releases/tag/v5.11-system-tools), download all three `ZackOS-i3.iso.part*` files, `SHA256SUMS` and `ZackOS-i3.iso.sha256` into one directory. On Linux, open a terminal there to verify the parts, join them and check the result.

```sh
sha256sum -c SHA256SUMS &&
  cat ZackOS-i3.iso.part00 ZackOS-i3.iso.part01 ZackOS-i3.iso.part02 > ZackOS-i3.iso &&
  sha256sum -c ZackOS-i3.iso.sha256
```

Boot `ZackOS-i3.iso` only after the final check prints `OK`. The [release notes](https://github.com/zackmsa777-a11y/Zackos/releases/tag/v5.11-system-tools) include Windows instructions. Other versions may have a different number of parts.

Already running v5.10? The separate `ZackOS-system-tools.iso` is a [repair disc](patches/zackos-installer/README.md#download-tools-and-administrator-access) for existing installations.

## Try it in a virtual machine

Start with two virtual CPUs, 4 GiB of RAM and a fresh 24 GiB virtual disk. Use BIOS or UEFI with Secure Boot off. Keep the same firmware mode after installation.

For **QEMU**, install `qemu-system-x86_64` and `qemu-img`. Run the launcher from the repository root to create the disk if needed and boot the ISO with VirtIO graphics.

```sh
./patches/zackos-installer/qemu-i3.sh zackos.qcow2 /path/to/ZackOS-i3.iso
```

For a temporary QEMU session, use `./patches/zackos-installer/qemu-i3.sh --try /path/to/ZackOS-i3.iso`. A guest restart keeps the installation. Closing QEMU discards the entire temporary disk.

For **VirtualBox**, choose Linux (64-bit), a SATA disk and VMSVGA graphics with 64 MiB of video memory. Leave 3D acceleration off and attach the ISO to the optical drive.

Choose **Try or install ZackOS** in GRUB. The live session signs in as `live`. Select **Try ZackOS** to explore i3. Open **Apps → Install ZackOS** to return to setup. Live changes stay in memory unless you have configured a persistence volume. Installation copies the original image, so save any live-session files you want to keep separately.

## Install ZackOS

**Installation erases the entire selected disk, including all partitions.** Back up anything you need and check the device name and capacity before confirming.

1. Click **Install ZackOS** (**Choose a disk** on v5.11). Select a destination disk, desktop and init system. The defaults are i3 and runit.
2. Set the computer name and create your account. Use your login password for `sudo` and the root password for `su`.
3. Review the destination and settings, confirm erasure and start installation.
4. Restart from the installed disk. For a graphical installation, sign in at LightDM with your new account. To launch the installed QEMU disk later, run `./patches/zackos-installer/qemu-i3.sh zackos.qcow2`.

| Installation from the i3 ISO | runit | SysVinit |
| --- | --- | --- |
| i3 | Offline | Offline |
| KDE Plasma X11 | Internet required | Internet required |
| Console only | Internet required | Offline |

Online profiles download packages through Nix. For a terminal-based setup, select **Text installer** in GRUB and follow the [console instructions](patches/zackos-installer/README.md#text-installer).

### i3 shortcuts

| Keys | Action |
| --- | --- |
| Super + D | Search applications |
| Super + Enter | Open Kitty with Zsh |
| Super + B | Open Firefox |
| Super + F2 | Open Thunar |
| Super + 1–5 | Switch workspace |
| Super + Shift + E | Open the power menu |

## Build and test

To change the desktop or installer, start in [`patches/zackos-installer/`](patches/zackos-installer/). The GTK interface and the text installer share [`core.py`](patches/zackos-installer/core.py). Desktop defaults live in [`desktop/`](patches/zackos-installer/desktop/), and [`zack-live-init.sh`](patches/live-boot/zack-live-init.sh) assembles the live filesystem.

Run the offline tests with the [Linux test dependencies](.github/workflows/desktop-checks.yml). Disk and power operations use simulated devices and temporary files.

```sh
python3 patches/zackos-installer/tests/test-power.py
xvfb-run -a python3 -m unittest discover -s patches/zackos-installer/tests
```

For installer or desktop changes, [refresh the v5.11 ISO](patches/zackos-installer/README.md#refresh-the-installer-and-desktop) without root access. Use a fresh output filename.

```sh
./patches/zackos-installer/refresh-iso.sh ZackOS-i3.iso ZackOS-dev.iso
```

With QEMU 6.1 or later, `qemu-img` and Python’s Pillow installed, check that the ISO opens the graphical installer offline and capture the live session.

```sh
python3 patches/zackos-installer/test-live-installer.py ZackOS-dev.iso --screenshot installer.png
```

See the [build guide](patches/zackos-installer/README.md#build-the-graphical-iso) to rebuild the kernel or refresh Nix packages and the [VM checks](.github/workflows/vm-checks.yml) for installation, sign-in and reboot tests on QEMU and VirtualBox.

The original LFS and XFCE build scripts are in [`scripts/`](scripts/) and [`scripts_chroot/`](scripts_chroot/). They assume a prepared build tree under `/app/lfs_build` with source archives in `sources/`. The ISO workflow above uses a prebuilt LFS base.
