# Install and use ZackOS

[Build Classic](../docs/build.md) · [Desktop screenshots](../docs/classic.md) · [v5.12 Orbit guide](https://github.com/zackmsa777-a11y/Zackos/blob/v5.12-orbit/installer/README.md)

In GRUB, choose **Try or install ZackOS** to start i3 as `live`. Select
**Try ZackOS** to explore and **Applications → Install ZackOS** to return.
For [text setup](#text-installer), choose **Text installer**, log in as
`root` with the live password `zackos` and run `zackinstall`.

![ZackOS Classic installer with Install and Try choices](../docs/images/classic/live-installer.png)

## Install and boot ZackOS in QEMU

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

**VirtualBox** users can choose Other Linux (64-bit), two CPUs, 4 GiB RAM,
a new 24 GiB SATA disk and VMSVGA graphics with 128 MiB video memory.
Skip unattended installation, leave 3D off and attach the Classic ISO.
Keep the same firmware mode (BIOS or UEFI) after installation. Disable
Secure Boot because the EFI loader is unsigned. Eject the ISO before booting
the installed disk. Run `uname -r` in the guest to check for `6.18.71`.

## Install from the live session

**Installation erases every partition on the selected disk.** Back up files
you need first. Setup copies the original read-only image, so save live files
separately even if you use persistence.

1. Select **Install ZackOS**, then choose the disk and **C library**.
   Choose **i3 desktop**, **[OxWM (X11)](#using-oxwm)**, **KDE Plasma** or **Console only**.
   [musl](#musl-desktops) installs all four offline. Under **Init system**, keep
   **BusyBox** or select **runit** for service supervision. Switching libraries
   keeps your desktop and remembers each library's init selection.
   GNU glibc uses runit or SysVinit. Plasma X11 and the GNU console with
   runit need internet access.
2. Enter a computer name, username and passwords for your account and root.
   Click **Review**.
3. [Review the disk](../docs/images/classic/review.png). Verify its model, size and path. Tick **Erase all data** for that
   device and click **Install ZackOS**.
4. When setup finishes, restart from disk. **Stay in live session** cancels
   the restart and returns to the desktop. **Esc** stops
   the 20-second countdown with the result still visible. For graphical installations, use your
   new account at the sign-in screen.

Choose an unused username of up to 32 characters.
Start with a lowercase letter or underscore. Lowercase letters, numbers,
underscores and hyphens are accepted. The computer name can contain up to
64 characters, with up to 63 per dot-separated label. Each password must
be nonblank and fit in 511 UTF-8 bytes for glibc or 256 for musl.

If no disk appears, attach an unused writable disk and choose **Refresh**.
Setup excludes mounted disks, live media and disks with a `ZACKPERSIST`
volume. It rechecks the device before partitioning. If you close the window,
the installation continues. Reopen it from **Applications** to see progress and logs.

Live changes stay in RAM unless an ext4 volume labeled `ZACKPERSIST` has
a regular `persistence.conf` file at its root. **Compatibility (no persistence)**
boots a text session without mounting that volume.

### Text installer

Choose **Text installer** in GRUB and sign in as `root` with the live
password `zackos`. Run `zackinstall`.

Choose `musl` or `2` at **C library**. At **Init system**, press Enter for
BusyBox or enter `2` for runit. Next choose **Desktop**.
For GNU glibc, press Enter to keep the defaults for Nix, runit and GRUB.
The desktop numbers are the same for both libraries. Enter `1` for a console,
`2` for i3 (the default), `3` for Plasma or `4` for OxWM.
Enter a listed name or number. Type `back` at a menu or the erase prompt
to change an earlier choice. Press **Ctrl+C** to cancel before
setup starts.

Choose a disk by number. Check its path and size before confirming the wipe,
then set the hostname and passwords. To stay in the live session after
installing i3 or OxWM, start setup with `zackinstall --no-reboot`.

### musl desktops

![KDE Plasma Wayland, runit and musl selected in the installer](../docs/images/classic/musl-setup.png)

Choose **musl** and leave the desktop set to **i3** for the Classic panel,
Applications menu, Kitty, Firefox ESR and Thunar. OxWM uses the same apps
and keyboard shortcuts. For a full desktop with Dolphin, Konsole and
System Settings, choose **[KDE Plasma Wayland](../docs/images/classic/musl-plasma.png)**. Sign in at SDDM for Plasma
or LightDM for i3 and OxWM. Use `sudo` with your own password.

The live environment stays on glibc. The installed system runs musl 1.2.6,
BusyBox 1.38.0 and Linux 6.18.71 LTS. Run `ldd /usr/bin/kitty` after
installation to see the musl loader. Allow at least 3 GiB for a tiling
desktop or 5 GiB for Plasma, plus the EFI partition and room for your files.
The desktop packages come from a pinned Alpine Linux snapshot. This
experimental build has no Nix, apk or automatic package updates.

### Check the init system

After booting from disk, run `cat /proc/1/comm` and `readlink /proc/1/exe`.
With runit selected, the executable is `/usr/local/bin/runit`. Run
`sv status /etc/service/*` as root to check the services. All profiles run
ACPI and console logins. Desktop installs also supervise the power service
and LightDM or SDDM. BusyBox still provides the shell tools on both profiles.

### musl console

Choose **Console only** for the smaller ash system. Use `busybox --list` to
see the commands, `ldd /bin/sh` to check the loader and `ip addr` to check
the first wired adapter. DHCP starts in the background. Press **Alt+F2** to
sign in as root for administration and **Alt+F1** to return to your console.

## Desktop and system settings

[LightDM sign-in](../docs/images/classic/login.png) · [Applications](../docs/images/classic/launcher.png) · [Kitty terminal](../docs/images/classic/kitty.png)

### Using i3

If you already use v5.12 i3, you can [switch to Classic and back](../docs/classic.md#switch-an-existing-v512-i3-account) without reinstalling.

Click **Applications** or press **Super + D**. Search by name, command or keyword.
Try `browser` to find Firefox. Use **↑** and **↓** to select a result and
**Enter** to open it. **Esc** or a click outside closes the launcher.

Click a workspace number to switch to it. Hover over a number for the
workspace name and shortcut, or scroll the list to reveal more workspaces.
Each display has a clock. Wider panels show the network state, volume
when a mixer is available, and the date. Hover over the clock for the
full date or over a shortened title for the full window name.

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
Edit `~/.config/i3/config` and press **Super + Shift + C** to reload key bindings.

* **Background.** Change `#303438` on the `zackos-panel background` line to
  a color of your choice. To use Orbit, remove `background '#303438'`
  from that line and uncomment the `feh` command below it. Press **Super + Shift + R**
  to restart i3 in place and apply the background. Your windows stay open.
* **CPU and memory.** Insert `env ZACKOS_METERS=1` immediately before
  `zackos-panel` on its startup line. Sign out and back in. CPU history
  appears at 720 pixels wide and memory usage at 865 pixels.

### Using OxWM

Select **OxWM (X11)** on the **Choose a disk** page of a [current Classic build](../docs/build.md#refresh-the-installer-and-desktop).
The live desktop stays on i3. After installation, LightDM and `startx` open
[OxWM](https://github.com/tonybanters/oxwm) with its own top bar.
Click **Applications** on the right or press **Super + D** to search.
**Super + Enter** opens Kitty, **Super + F2** opens Thunar and **Super + B** opens Firefox.

| Shortcut | Action |
| --- | --- |
| Super + 1–5 | View a tag |
| Super + Shift + 1–5 | Send the focused window to a tag |
| Super + Ctrl + 1–5 | Add or remove a tag from the current view |
| Super + Shift + D | Run a command with dmenu |
| Super + J or K | Focus the next or previous window |
| Super + Shift + J or K | Change the window order |
| Super + H or L | Shrink or grow the main area |
| Super + Space | Cycle layouts |
| Super + T | Return to tiling |
| Super + Shift + Space | Float the focused window or tile it again |
| Super + F | Toggle full screen |
| Super + Shift + Q | Close the focused window |
| Super + F1 or Super + Shift + / | Open **Applications → OxWM Manual** (`man oxwm`) in Kitty |

Save your work, then press and release **Super + Shift + E**. Within one
second press **E** to log out, **R** to restart or **P** to power off.
**Esc** cancels. **L** locks the screen on systems with an i3lock PAM
configuration.

Edit [`~/.config/oxwm/config.lua`](desktop/oxwm/config.lua), check it with
`oxwm --validate` and press **Super + Shift + R** to reload. The background
command runs at sign-in. The original ZackOS settings are in
`/etc/skel/.config/oxwm/config.lua`.

### KDE Plasma X11

The bottom panel contains **Applications**, a taskbar with window
titles, the system tray, a clock and **Show Desktop**. A switcher appears
when you use multiple virtual desktops. Dolphin, Konsole and System
Settings are pinned to the taskbar. Right-click the panel to enter Edit
Mode.

To use the Orbit wallpaper, right-click the desktop, choose **Desktop
and Wallpaper** and change the wallpaper type from **Plain Color** to
**Image**. Select **ZackOS Orbit** and click **Apply**.

### Terminal settings

Kitty and Konsole start Zsh. Type a command prefix and press **↑** or **↓**
to search history. Brackets in the prompt show a nonzero exit status.

Kitty and Konsole open at the prompt. Run `fastfetch` for system details.
To show them automatically in new graphical terminals, add
`export ZACKOS_FASTFETCH=1` to `~/.zshenv`. The optional summary adapts
to the window size and stays hidden in panes smaller than 40×9 characters.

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
To restore the Orbit boot menu on an installed system, change
`/boot/grub/zackos/theme.txt` to `/boot/grub/zackos/orbit.txt` on the
`set theme` line in `/boot/grub/splash.cfg`.

QEMU’s legacy VMware SVGA II adapter uses the firmware framebuffer.
VirtualBox VMSVGA uses the native driver.
