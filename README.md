# ZackOS

ZackOS is an x86-64 Linux distribution built from source. The current installer offers i3, [OxWM](docs/classic.md#install-oxwm), KDE Plasma X11 and a console-only system.

**[Download v5.12 Orbit](https://github.com/zackmsa777-a11y/Zackos/releases/tag/v5.12-orbit)** · [Installation guide](installer/README.md) · [Build and test](docs/build.md) · [All releases](https://github.com/zackmsa777-a11y/Zackos/releases)

## Classic desktop

The current source tree boots to a charcoal i3 desktop with a 30-pixel panel, five numbered workspaces and a searchable Applications menu. Choose [**OxWM (X11)**](docs/images/classic/oxwm.png) during setup for dynamic tiling with a compact tag bar. Both i3 and OxWM install offline. The installer fits a 640×480 screen. KDE Plasma X11 uses a single bottom taskbar.

![ZackOS Classic with the Applications menu open](docs/images/classic/launcher.png)

[See the boot menu, installer and terminal](docs/classic.md) · [Build Classic](docs/build.md#refresh-the-installer-and-desktop) · [Switch from v5.12 i3](docs/classic.md#switch-an-existing-v512-i3-account) · [Change the desktop settings](installer/README.md#desktop-and-system-settings)

## Get the ISO

These links and checksums are for **[v5.12 Orbit](docs/v5.12.md)**. For OxWM, [build the current Classic image](docs/build.md#refresh-the-installer-and-desktop).

Save all three parts and both checksum files in one empty folder. The joined image is 2.28 GiB. Allow 5 GiB of free space while joining it.

[Part 00](https://github.com/zackmsa777-a11y/Zackos/releases/download/v5.12-orbit/ZackOS-i3.iso.part00) · [Part 01](https://github.com/zackmsa777-a11y/Zackos/releases/download/v5.12-orbit/ZackOS-i3.iso.part01) · [Part 02](https://github.com/zackmsa777-a11y/Zackos/releases/download/v5.12-orbit/ZackOS-i3.iso.part02) · [SHA256SUMS](https://github.com/zackmsa777-a11y/Zackos/releases/download/v5.12-orbit/SHA256SUMS) · [ISO checksum](https://github.com/zackmsa777-a11y/Zackos/releases/download/v5.12-orbit/ZackOS-i3.iso.sha256)

**Linux** — Open a terminal in the download folder and run

```sh
sha256sum -c SHA256SUMS &&
  cat ZackOS-i3.iso.part00 ZackOS-i3.iso.part01 ZackOS-i3.iso.part02 > ZackOS-i3.iso &&
  sha256sum -c ZackOS-i3.iso.sha256
```

**Windows** — Open Command Prompt in the same folder and run

```bat
copy /b ZackOS-i3.iso.part00+ZackOS-i3.iso.part01+ZackOS-i3.iso.part02 ZackOS-i3.iso
certutil -hashfile ZackOS-i3.iso SHA256
```

Boot `ZackOS-i3.iso` only after its hash matches `ZackOS-i3.iso.sha256`.

## Try the desktop

Give the VM two CPUs, 4 GiB RAM and a blank 24 GiB disk. Use BIOS or UEFI with Secure Boot off. Choose **Try or install ZackOS** in GRUB, then **Try ZackOS**. Press **Super+D** for apps, **Super+Enter** for Kitty, **Super+B** for Firefox or **Super+F2** for files.

With QEMU installed, run this from the repository root for a temporary session.

```sh
./installer/qemu-i3.sh --try /path/to/ZackOS-i3.iso
```

Closing QEMU discards the temporary disk. See the [VM guide](installer/README.md#install-and-boot-zackos-in-qemu) to keep an installation or use VirtualBox.

**Installing ZackOS erases every partition on the selected disk.** Back up your files and check the model, capacity and device path on the [review screen](docs/images/classic/review.png) before you confirm.

## Source tree

| Directory | What’s inside |
| --- | --- |
| [`installer/`](installer/) | GTK and text installers, [desktop defaults](installer/desktop/), ISO builders and tests |
| [`system/`](system/) | Live boot, kernel configuration and system defaults |
| [`base/`](base/) | Original [Linux From Scratch 12.4](https://www.linuxfromscratch.org/lfs/view/12.4/) build stages and BLFS archives |
| [`docs/`](docs/) | [Build instructions](docs/build.md), [release checks](docs/v5.12.md) and screenshots |

To work on the installer or desktop, start with the [offline refresh](docs/build.md#refresh-the-installer-and-desktop). It reuses the verified v5.11 kernel and packages.
