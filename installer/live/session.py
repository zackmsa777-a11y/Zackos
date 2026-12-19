"""Prepare the temporary graphical account before SysV starts its X session."""
from pathlib import Path
import pwd
import shutil
import subprocess
import sys

PAYLOAD = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PAYLOAD))
import core


def prepare_live_account():
    try:
        user = pwd.getpwnam("live")
        mode = "x"  # Only create a missing config on persistent media.
    except KeyError:
        subprocess.run(["/usr/sbin/useradd", "-m", "-s", core.DESKTOP_SHELL, "live"], check=True)
        user = pwd.getpwnam("live")
        mode = "w"  # Replace the installed desktop defaults copied from /etc/skel.
    if user.pw_uid < 1000 or user.pw_uid == 65534:
        raise SystemExit("Invalid live account")
    # The live account has no password. If we let i3lock run, nobody can unlock it.
    defaults = (PAYLOAD / "desktop/i3.conf").read_text().splitlines(keepends=True)
    settings = "".join(line for line in defaults
                       if not (line.lstrip().startswith("bindsym ") and "i3lock" in line))
    settings += (
        '\nfor_window [class="ZackInstaller"] floating enable, border pixel 0, move position center\n'
        'exec --no-startup-id /usr/local/bin/zackos-install\n')
    # The home directory might be on a persistent USB stick. Even the existence
    # check needs to run as the live user.
    config = Path(user.pw_dir, ".config/i3/config")
    writer = """
from pathlib import Path
import sys
config = Path(sys.argv[1])
config.parent.mkdir(parents=True, exist_ok=True)
try:
    with config.open(sys.argv[2]) as output:
        output.write(sys.stdin.read())
except FileExistsError:
    pass
"""
    subprocess.run(["/usr/bin/python3", "-I", "-c", writer, str(config), mode],
                   input=settings, text=True, user=user.pw_uid, group=user.pw_gid, extra_groups=[], check=True)


def main():
    if "zackos.desktop=1" not in Path("/proc/cmdline").read_text().split():
        raise SystemExit("The live desktop requires the graphical installer boot entry")
    profile = Path("/usr/local/share/zackos-media/profile").read_text().strip()
    current = Path("/nix/var/nix/profiles/default")
    current.unlink(missing_ok=True)
    current.symlink_to(profile)
    core.TARGET = "/"
    core.configure_tiling_session("i3")
    core.write_tiling_config("i3")
    fonts = Path("/etc/fonts/conf.d/10-zackos-live.conf")
    fonts.parent.mkdir(parents=True, exist_ok=True)
    fonts.write_text('<fontconfig><dir>/nix/var/nix/profiles/default/share/fonts</dir></fontconfig>\n')
    prepare_live_account()
    core.configure_power("sysvinit", "live", live=True)
    subprocess.run(["udevadm", "control", "--reload"], check=False)
    subprocess.run(["udevadm", "trigger", "--subsystem-match=drm"], check=False)
    launcher = Path("/usr/local/bin/zackos-install")
    launcher.write_text('#!/bin/sh\nexec /usr/local/share/zackos-media/gtk-python '
                        '/usr/local/lib/zackos-installer/live/gui.py "$@"\n')
    launcher.chmod(0o755)
    apps = Path("/usr/local/share/applications")
    apps.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(PAYLOAD / "live/org.zackos.Installer.desktop", apps / "org.zackos.Installer.desktop")
    (apps / "org.zackos.Installer.desktop").chmod(0o644)
    driver = Path("/run/opengl-driver")
    if not driver.exists():
        driver.symlink_to(current)
    Path("/run/dbus").mkdir(exist_ok=True)
    if not Path("/run/dbus/system_bus_socket").exists():
        subprocess.run([str(current / "bin/dbus-daemon"), "--system", "--fork", "--nopidfile"], check=True)


if __name__ == "__main__":
    main()
