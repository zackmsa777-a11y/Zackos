# ZackOS Classic

Classic boots into i3. [Download the prerelease](../README.md#get-the-iso) or [build the current ISO](build.md#refresh-the-installer-and-desktop) for Linux 6.18.71 LTS and a choice of GNU glibc or [musl](../installer/README.md#musl-desktops). Both support i3, [OxWM](#install-oxwm), KDE Plasma and a console.

The [upstream fix for CVE-2026-99999](https://www.cve.org/CVERecord?id=CVE-2026-99999) is included from 6.18.57 in the 6.18 series. Run `uname -r` in the guest to check its running kernel. Booting a new ISO leaves an existing installation unchanged.

## Use the Classic patch

**Archived build.** This patch and the [Orbit desktop switch](#switch-an-existing-v512-i3-account) change the desktop only. The patched ISO still runs 6.16.1. Use the current build for the kernel fix.

On the ZackOS website, open **Download → ZackOS Classic** for the 5.1 MiB patch kit and its checksum. The kit creates a new bootable ISO and leaves your original image and installed system alone. You can also [build Classic from source](build.md#refresh-the-installer-and-desktop).

On Linux, install `unzip` and `xdelta3`. Put the kit and its checksum beside the [joined and verified 5.12 Orbit image](https://github.com/zackmsa777-a11y/Zackos/blob/v5.12-orbit/README.md#get-the-iso). Allow an extra 2.5 GB for the output. Run these commands from that folder.

```sh
sha256sum -c ZackOS-Classic-OxWM-patch.zip.sha256 &&
  unzip ZackOS-Classic-OxWM-patch.zip -d classic &&
  cd classic &&
  bash make-iso.sh ../ZackOS-i3.iso
```

If you have the original Classic image, use `../ZackOS-Classic.iso` in the last command. The script selects the patch by the image checksum and verifies the result. On Windows or macOS, see the manual commands in the kit’s `README.txt`.

The output is `classic/ZackOS-Classic-OxWM.iso`. Its SHA-256 for this kit is

```text
f94e6f20a8113b679cfd32aa0e08b9c920cc21e735ad94cbec18b51f20ba4f61
```

## Try it

Choose **Try or install ZackOS** in the [boot menu](images/classic/grub.png), then **Try ZackOS**. Click **Applications** or press **Super+D**. Type a name, command or keyword and press **Enter**. The live menu includes a shortcut back to setup.

![The live Applications menu with the installer and eight programs](images/classic/live-apps.png)

Click **1** through **5** to switch workspaces. Hover for their names. **Super+Shift+2** sends the focused window to the second workspace and **Super+2** takes you there. The panel shows the active window title and clock. When there is space, it also shows the network state, volume if a mixer is present, and date.

**Super+Enter** opens [Kitty at a Zsh prompt](images/classic/kitty.png). Run `fastfetch` for [system information](images/classic/fastfetch.png). Press **Super+F2** to open Thunar beside the terminal.

![Kitty and Thunar tiled in the same workspace](images/classic/thunar.png)

KDE Plasma puts [Applications](images/classic/musl-plasma.png), window titles and the clock on [one bottom panel](images/classic/plasma-desktop.png). Press Super to open the menu, then choose [Dolphin](images/classic/musl-dolphin.png) to browse your files. Ctrl+Alt+T opens [Konsole](images/classic/plasma-konsole.png) with the same Zsh prompt. Plasma on musl uses Wayland and installs offline. [Plasma X11 on GNU](images/classic/plasma-launcher.png) needs internet during setup.

To show the C library, init system and desktop in [Fastfetch](images/classic/musl-fastfetch.png), save [this preset](images/classic/musl-fastfetch.jsonc) on a Classic musl desktop and run `fastfetch --config musl-fastfetch.jsonc` from the same directory. The preset reads the version from the installed musl loader.

See [desktop settings](../installer/README.md#desktop-and-system-settings) to use the Orbit background, show CPU and memory usage or run Fastfetch automatically.

## Install from the ISO

Open **Applications → Install ZackOS**. The [640×480 layout](images/classic/compact-welcome.png) keeps the panel visible on small displays. For an offline graphical installation, choose **i3** or [**OxWM (X11)**](images/classic/oxwm-setup.png). A new installation erases the entire selected disk. Check its model, capacity and device path on the review screen.

[Welcome](images/classic/live-installer.png) · [Disk review](images/classic/review.png) · [Startup](images/classic/boot-splash.png) · [Sign in](images/classic/login.png) · [Installed applications](images/classic/launcher.png) · [Installation guide](../installer/README.md)

## Install OxWM

Select **Desktop → OxWM (X11)** on the disk page. In the text installer, enter `4` or `oxwm` at the desktop prompt. GNU offers SysVinit or runit. On musl, choose BusyBox or runit. The live ISO still starts i3.

![OxWM chosen in the Classic installer on a 640×480 display](images/classic/oxwm-setup.png)

After signing in, press **Super+Enter** for Kitty and **Super+F2** for Thunar. OxWM tiles the two windows side by side. **Super+Space** cycles through layouts and **Super+T** returns to tiling.

![OxWM with Fastfetch in Kitty on the left and Thunar on the right](images/classic/oxwm.png)

Click [**Applications**](images/classic/oxwm-apps.png) at the right of the bar or press **Super+D**. Choose **OxWM Manual** or press **Super+F1** for the [shortcuts and configuration](../installer/README.md#using-oxwm). Press **q** to close the manual.

## Switch an existing v5.12 i3 account

The optional [desktop switch](../installer/classic-i3.py) changes i3, the panel, the menu, Kitty and Zsh for one user. It also loads Classic XTerm colors if you have no `~/.Xresources`. The system boot menu, LightDM and other accounts stay as they are.

Run these commands as the desktop user in the source tree's `installer/` directory or in the extracted i3 kit. Running the script without an argument only checks compatibility.

```sh
python3 classic-i3.py check
python3 classic-i3.py apply
```

Save your work, sign out with **Super+Shift+E**, then **E**, and sign back in. A reload leaves the old panel process running.

The switch compares `~/.config/i3/config`, `~/.config/kitty/kitty.conf` and `~/.zshrc` with their originals in `/etc/skel`. It stops if a file differs, is missing or is redirected. It saves all three files under `~/.config/zackos-classic/` before linking the new settings. Keep that directory while Classic is active.

To return to Orbit, run the following from the same directory and sign out and back in again.

```sh
python3 classic-i3.py restore
```

Restore keeps your Classic files in a directory named `~/.config/zackos-classic-saved-*`. If an editor replaced a settings link with a new file, the switch stops to protect your edits. Keep a copy of that file before restoring its link.
