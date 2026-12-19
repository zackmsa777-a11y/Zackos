# ZackOS Classic

Classic is the current desktop in the source tree. The [v5.12 Orbit release](v5.12.md) still ships the previous desktop. You can [build a new ISO](build.md#refresh-the-installer-and-desktop) or [switch an existing i3 account](#switch-an-existing-v512-i3-account).

## Try it

Choose **Try or install ZackOS** in the [boot menu](images/classic/grub.png), then **Try ZackOS**. Click **Applications** or press **Super+D**. Type a name, command or keyword and press **Enter**. The live menu includes a shortcut back to setup.

![The live Applications menu with the installer and eight programs](images/classic/live-apps.png)

Click **1** through **5** to switch workspaces. Hover for their names. **Super+Shift+2** sends the focused window to the second workspace and **Super+2** takes you there. The panel shows the active window title and clock. When there is space, it also shows the network state, volume if a mixer is present, and date.

**Super+Enter** opens [Kitty at a Zsh prompt](images/classic/kitty.png). Run `fastfetch` for [system information](images/classic/fastfetch.png). Press **Super+F2** to open Thunar beside the terminal.

![Kitty and Thunar tiled in the same workspace](images/classic/thunar.png)

The optional KDE Plasma X11 session puts [Applications](images/classic/plasma-launcher.png), window titles and the clock on [one bottom panel](images/classic/plasma-desktop.png). [Konsole](images/classic/plasma-konsole.png) opens at the same Zsh prompt. Installing Plasma requires an internet connection.

See [desktop settings](../installer/README.md#desktop-and-system-settings) to use the Orbit background, show CPU and memory usage or run Fastfetch automatically.

## Install from the ISO

Open **Applications → Install ZackOS**. The [640×480 layout](images/classic/compact-welcome.png) keeps the panel visible on small displays. For an offline graphical installation, choose **i3** or [**OxWM (X11)**](images/classic/oxwm-setup.png). A new installation erases the entire selected disk. Check its model, capacity and device path on the review screen.

[Welcome](images/classic/live-installer.png) · [Disk review](images/classic/review.png) · [Startup](images/classic/boot-splash.png) · [Sign in](images/classic/login.png) · [Installed applications](images/classic/launcher.png) · [Installation guide](../installer/README.md)

## Install OxWM

Select **Desktop → OxWM (X11)** on the disk page. In the text installer, enter `4` or `oxwm` at the desktop prompt. Both SysVinit and runit are supported. The live ISO still starts i3.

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
