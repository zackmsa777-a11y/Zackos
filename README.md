# ZackOS Classic

ZackOS is an x86-64 Linux distribution built from source with Linux From Scratch. **Classic** starts in i3 with a charcoal background, five workspaces and a searchable Applications menu. You can try it from the live image before you install.

**[Download Classic 5.13 RC1](#get-the-iso)** · [Build from source](docs/build.md#refresh-the-installer-and-desktop) · [Installation guide](installer/README.md) · [Screenshots](docs/classic.md#try-it) · [Earlier images](https://github.com/zackmsa777-a11y/Zackos/releases)

**Linux 6.18.71 LTS** runs on the live system and on new installations. It includes the upstream fix for [CVE-2026-99999](https://www.cve.org/CVERecord?id=CVE-2026-99999). Run `uname -r` after booting from disk to check the active kernel.

![ZackOS Classic running OxWM with Kitty and Thunar side by side](docs/images/classic/oxwm.png)

## Classic desktop

Choose **GNU glibc** or [**musl**](installer/README.md#musl-desktops) on the disk page. Both offer [i3](docs/images/classic/launcher.png), [OxWM](docs/classic.md#install-oxwm), KDE Plasma and a text console. The live image starts in i3 on glibc.

| C library | i3 and OxWM | KDE Plasma | Init system |
| --- | --- | --- | --- |
| GNU glibc | X11, offline | [X11](docs/images/classic/plasma-launcher.png), internet required | runit or SysVinit |
| musl | X11, offline | [Wayland](docs/images/classic/musl-plasma.png), offline | BusyBox (default) or runit |

In i3 and OxWM, press **Super+D** to find an application, **Super+Enter** for Kitty or **Super+F2** for Thunar. In OxWM, **Super+F1** opens the manual. On Plasma, press **Super** for Applications or **Ctrl+Alt+T** for Konsole. The [graphical installer](docs/images/classic/compact-welcome.png) fits a 640×480 display.

Already using i3 on Orbit? [Switch your account to Classic](docs/classic.md#switch-an-existing-v512-i3-account) without reinstalling, or [change individual settings](installer/README.md#desktop-and-system-settings).

## Get the ISO

[Classic 5.13 RC1](https://github.com/zackmsa777-a11y/Zackos/releases/tag/v5.13-classic-rc1) is a **prerelease for virtual machine testing**. Save both parts and the two checksum files in one folder. Allow 7 GiB of free space for the parts and the joined 3.22 GiB image.

[Part 00](https://github.com/zackmsa777-a11y/Zackos/releases/download/v5.13-classic-rc1/ZackOS-Classic-6.18.71-r5.iso.part00) · [Part 01](https://github.com/zackmsa777-a11y/Zackos/releases/download/v5.13-classic-rc1/ZackOS-Classic-6.18.71-r5.iso.part01) · [SHA256SUMS](https://github.com/zackmsa777-a11y/Zackos/releases/download/v5.13-classic-rc1/SHA256SUMS) · [ISO checksum](https://github.com/zackmsa777-a11y/Zackos/releases/download/v5.13-classic-rc1/ZackOS-Classic-6.18.71-r5.iso.sha256)

**Windows** — Open Command Prompt in the download folder. Compare the printed hash with the ISO checksum before booting.

```bat
copy /b ZackOS-Classic-6.18.71-r5.iso.part00+ZackOS-Classic-6.18.71-r5.iso.part01 ZackOS-Classic-6.18.71-r5.iso
certutil -hashfile ZackOS-Classic-6.18.71-r5.iso SHA256
type ZackOS-Classic-6.18.71-r5.iso.sha256
```

**Linux** — Verify the parts, join them in order and check the result.

```sh
sha256sum -c SHA256SUMS &&
  cat ZackOS-Classic-6.18.71-r5.iso.part00 ZackOS-Classic-6.18.71-r5.iso.part01 > ZackOS-Classic-6.18.71-r5.iso &&
  sha256sum -c ZackOS-Classic-6.18.71-r5.iso.sha256
```

For a musl install, choose **C library → musl**, then **Init system → runit** or leave BusyBox selected. Both work offline. The [5.12 Orbit image](https://github.com/zackmsa777-a11y/Zackos/blob/v5.12-orbit/README.md#get-the-iso) and [archived Classic patch](docs/classic.md#use-the-classic-patch) still use Linux 6.16.1.

## Try the desktop

Give the VM two CPUs, 4 GiB RAM and a blank 24 GiB disk. Use BIOS or UEFI with Secure Boot off. Choose **Try or install ZackOS** in GRUB, then **Try ZackOS**. Press **Super+D** for apps, **Super+Enter** for Kitty, **Super+B** for Firefox or **Super+F2** for files.

With QEMU installed, run this from the repository root for a temporary session. For Orbit, use `ZackOS-i3.iso` in the same command.

```sh
./installer/qemu-i3.sh --try /path/to/ZackOS-Classic-6.18.71-r5.iso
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

The [offline refresh](docs/build.md#refresh-the-installer-and-desktop) keeps the verified v5.11 userspace and desktop packages and replaces the kernel, modules and installer.
