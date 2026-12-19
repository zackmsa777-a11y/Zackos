# ZackOS Classic

ZackOS is an x86-64 Linux distribution built from source with Linux From Scratch. **Classic** starts in i3 with a charcoal background, five workspaces and a searchable Applications menu. You can try it from the live image before you install.

**[Build Classic](docs/build.md#refresh-the-installer-and-desktop)** · [Use the Classic patch](docs/classic.md#use-the-classic-patch) · [Installation guide](installer/README.md) · [Screenshots](docs/classic.md#try-it) · [Download 5.12 Orbit](#get-the-iso)

![ZackOS Classic running OxWM with Kitty and Thunar side by side](docs/images/classic/oxwm.png)

## Classic desktop

On **Choose a disk**, leave **Desktop** set to [i3](docs/images/classic/launcher.png) or select [**OxWM (X11)**](docs/classic.md#install-oxwm) for automatic tiling. In the text installer, enter `4` or `oxwm`. Both desktops install offline with runit or SysVinit.

Press **Super+D** to find an application, **Super+Enter** for Kitty or **Super+F2** for Thunar. In OxWM, **Super+F1** opens the manual. The [graphical installer](docs/images/classic/compact-welcome.png) fits a 640×480 display.

[KDE Plasma X11](docs/images/classic/plasma-launcher.png) has one bottom panel and needs an internet connection during setup. For a text-only system, choose **Console only** with SysVinit to install offline.

Already using i3 on Orbit? [Switch your account to Classic](docs/classic.md#switch-an-existing-v512-i3-account) without reinstalling, or [change individual settings](installer/README.md#desktop-and-system-settings).

## Get the ISO

The [5.12 Orbit release](https://github.com/zackmsa777-a11y/Zackos/releases/tag/v5.12-orbit) is the base for the **Classic patch**. You can boot Orbit directly for the [earlier desktop](docs/v5.12.md). To install OxWM, [apply the patch](docs/classic.md#use-the-classic-patch) after joining the parts, or [build Classic from source](docs/build.md#refresh-the-installer-and-desktop).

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

Check that the joined image matches `ZackOS-i3.iso.sha256`. The patched image has its [own filename and checksum](docs/classic.md#use-the-classic-patch).

## Try the desktop

Give the VM two CPUs, 4 GiB RAM and a blank 24 GiB disk. Use BIOS or UEFI with Secure Boot off. Choose **Try or install ZackOS** in GRUB, then **Try ZackOS**. Press **Super+D** for apps, **Super+Enter** for Kitty, **Super+B** for Firefox or **Super+F2** for files.

With QEMU installed, run this from the repository root for a temporary session. For Orbit, use `ZackOS-i3.iso` in the same command.

```sh
./installer/qemu-i3.sh --try /path/to/ZackOS-Classic-OxWM.iso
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
