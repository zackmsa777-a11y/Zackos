# Install and use ZackOS

[Get the ISO](../README.md#get-the-iso) · [Build from source](../docs/build.md) · [Release checks](../docs/v5.12.md)

In GRUB, choose **Try or install ZackOS** to start i3 as `live`. Select
**Try ZackOS** to explore and **Apps → Install ZackOS** to return.
For [text setup](#text-installer), choose **Text installer**, log in as
`root` with the live password `zackos` and run `zackinstall`.

![ZackOS installer with Install and Try choices](../docs/images/live-installer.png)

## Install and boot i3 in QEMU

Install `qemu-system-x86_64` and `qemu-img`. Run the launcher from
`installer/` with your ISO path.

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

1. Select **Install ZackOS**, then choose a disk, desktop and init system.
   The i3 ISO supports offline installation of i3 with either init system
   and **Console only** with **SysVinit**. Plasma and the console with
   runit need internet access for Nix packages.
2. Enter a computer name, username and passwords for your account and root.
   Click **Review**.
3. [Review the disk](../docs/images/review.png). Verify its model, size and path. Tick **Erase all data** for that
   device and click **Install ZackOS**.
4. When setup finishes, restart from disk. **Stay in live session** cancels
   the restart and returns to the desktop. **Esc** stops
   the 20-second countdown with the result still visible. Sign in to i3 or
   Plasma at LightDM with your new account.

Choose an unused username of up to 32 characters.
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
boots a text session without mounting that volume.

### Text installer

Choose **Text installer** in GRUB and sign in as `root` with the live
password `zackos`. Run `zackinstall`.

Press **Enter** at the profile prompts to accept glibc, Nix,
runit, GRUB and i3. For Plasma, choose `plasma-x11` and create a regular
user when prompted. For an offline console, choose `sysvinit` and `none`.
Enter a listed name or number. Type `back` at a menu or the erase prompt
to change an earlier choice. Press **Ctrl+C** to cancel before
setup starts.

Choose a disk by number. Check its path and size before confirming the wipe,
then set the hostname and passwords. To stay in the live session after
installing i3, start setup with `zackinstall --no-reboot`.

## Desktop and system settings

[LightDM sign-in](../docs/images/login.png) · [Apps menu](../docs/images/desktop.png) · [Kitty terminal](../docs/images/kitty.png)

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
