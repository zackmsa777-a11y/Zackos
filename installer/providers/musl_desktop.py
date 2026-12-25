"""Native desktop packages for the BusyBox system."""
import os
from pathlib import Path
import shutil
import subprocess

from . import musl

INSTALLER = Path(__file__).resolve().parents[1]
MEDIA = Path("/mnt/cdrom/musl")
GROUPS = {
    "wheel": 10, "disk": 6, "kmem": 2, "audio": 18, "video": 27, "input": 28,
    "render": 29, "power": 30, "plugdev": 31, "shadow": 42, "utmp": 43, "lp": 7,
    "cdrom": 19, "dialout": 20, "tape": 21, "kvm": 34, "netdev": 35, "users": 100,
}
SERVICES = {"messagebus": 81, "lightdm": 82, "sddm": 83, "polkitd": 84, "nobody": 65534}


def minimum_mib(choice):
    return {"none": 512, "plasma-wayland": 5120}.get(choice, 3072)


def layers(choice):
    yield "common.tar.gz"
    if choice == "plasma-wayland":
        yield "plasma.tar.gz"


def verify(choice, username):
    if not username or username in GROUPS or username in SERVICES:
        raise ValueError("Choose a different username. Desktop services reserve this name.")
    try:
        sums = (musl.PAYLOAD / "desktop.sha256").read_text().splitlines()
        expected = {name: digest for digest, name in (line.split() for line in sums)}
        files = [MEDIA / name for name in layers(choice)]
        if choice == "oxwm":
            files.append(musl.PAYLOAD / "oxwm")
        checks = "".join(f"{expected[path.name]}  {path}\n" for path in files)
        subprocess.run(["sha256sum", "-c", "--quiet", "-"], input=checks, text=True,
                       check=True, capture_output=True, timeout=1800)
    except (OSError, KeyError, ValueError, subprocess.SubprocessError) as exc:
        raise ValueError("The musl desktop files are missing or damaged. Check the ISO.") from exc


def accounts(root, username):
    passwd = root / "etc/passwd"
    passwd.write_text(passwd.read_text().replace(f"/home/{username}:/bin/sh", f"/home/{username}:/bin/zsh"))
    memberships = {key: username for key in ("wheel", "audio", "video", "render", "power", "plugdev")}
    memberships["video"] += ",sddm"
    with (root / "etc/group").open("a") as group:
        for name, gid in {**GROUPS, **SERVICES}.items():
            group.write(f"{name}:x:{gid}:{memberships.get(name, '')}\n")
    with passwd.open("a") as users, (root / "etc/shadow").open("a") as shadow:
        for name, uid in SERVICES.items():
            home = f"/var/lib/{name}" if name in ("sddm", "lightdm") else "/"
            users.write(f"{name}:x:{uid}:{uid}:{name}:{home}:/bin/false\n")
            shadow.write(f"{name}:!:0:0:99999:7:::\n")
    sudoers = root / "etc/sudoers"
    sudoers.unlink()
    sudoers.write_text("root ALL=(ALL:ALL) ALL\n%wheel ALL=(ALL:ALL) ALL\n")
    sudoers.chmod(0o440)
    for name in ("usr/bin/sudo", "usr/bin/passwd", "usr/lib/polkit-1/polkit-agent-helper-1"):
        (root / name).chmod(0o4755)
    helper = root / "usr/libexec/dbus-daemon-launch-helper"
    os.chown(helper, 0, SERVICES["messagebus"])
    helper.chmod(0o4750)
    # The lock screen runs as the user. Only PAM's helper needs to read shadow.
    os.chown(root / "etc/shadow", 0, GROUPS["shadow"])
    (root / "etc/shadow").chmod(0o640)
    helper = root / "usr/sbin/unix_chkpwd"
    os.chown(helper, 0, GROUPS["shadow"])
    helper.chmod(0o2755)


def prepare_greeter(root, name):
    uid = SERVICES[name]
    home = root / "var/lib" / name
    for folder in (home, home / ".config", home / ".config/gtk-3.0"):
        folder.mkdir(mode=0o750, parents=True, exist_ok=True)
        os.chown(folder, uid, uid)


def unpack(root, choice, username):
    # Console installs use one BusyBox directory. Packages need separate bin and sbin.
    for name in ("sbin", "usr/bin", "usr/sbin"):
        (root / name).unlink()
        (root / name).mkdir()
    for name in layers(choice):
        subprocess.run(["tar", "-xzf", MEDIA / name, "--no-same-owner", "-C", root], check=True)
    for path in (root / "bin").iterdir():
        if path.is_symlink() and os.readlink(path) == "busybox":
            for directory in ("sbin", "usr/bin", "usr/sbin"):
                link = root / directory / path.name
                if not os.path.lexists(link):
                    link.symlink_to(os.path.relpath(path, link.parent))
    (root / "usr/lib/libc.musl-x86_64.so.1").symlink_to("libc.so")
    (root / "usr/bin/firefox").symlink_to("firefox-esr")
    desktop = root / "usr/share/applications"
    (desktop / "org.mozilla.firefox-esr.desktop").rename(desktop / "firefox.desktop")
    for folder in ("usr/local/bin", "usr/local/sbin", "usr/local/lib", "var/cache", "var/lib/dbus", "var/tmp",
                   "var/empty", "etc/xdg", "etc/udev/rules.d", "etc/X11", "etc/pam.d"):
        (root / folder).mkdir(exist_ok=True, parents=True)
    (root / "var/tmp").chmod(0o1777)
    (root / "var/lib/dbus/machine-id").symlink_to("/etc/machine-id")
    (root / "etc/mtab").symlink_to("/proc/self/mounts")
    (root / "etc/motd").write_text("Use sudo with your account password for administration.\n")
    accounts(root, username)
    release = root / "etc/os-release"
    release.write_text(release.read_text().replace("musl console", f"musl {choice}"))
    (root / "etc/udev/rules.d/70-zackos-render.rules").write_text(
        'SUBSYSTEM=="drm", KERNEL=="renderD*", GROUP="render", MODE="0660"\n')
    scripts = {"desktop/musl/rc.desktop": "etc/rc.desktop",
               "desktop/musl/cache-desktop": "usr/local/sbin/cache-desktop",
               "desktop/musl/zackos-audio": "usr/local/lib/zackos-audio",
               "power/zackos-power": "usr/local/bin/zackos-power"}
    if choice == "plasma-wayland":
        prepare_greeter(root, "sddm")
        scripts["desktop/musl/zackos-plasma"] = "usr/local/lib/zackos-plasma"
        shutil.copyfile(INSTALLER / "desktop/musl/sddm.conf", root / "etc/sddm.conf")
        theme = root / "usr/share/sddm/themes/breeze"
        (theme / "theme.conf.user").write_text("[General]\ntype=color\ncolor=#303438\nbackground=\n")
        shutil.copyfile(INSTALLER / "desktop/login/avatar.png", root / "usr/share/sddm/faces/.face.icon")
        autostart = root / "etc/xdg/autostart"
        autostart.mkdir(exist_ok=True)
        (autostart / "zackos-audio.desktop").write_text(
            "[Desktop Entry]\nName=PipeWire\nType=Application\nExec=/usr/local/lib/zackos-audio\n")
    else:
        scripts["desktop/musl/zackos-panel"] = "usr/local/bin/zackos-panel"
        panel = root / "usr/local/lib/zackos-panel"
        panel.mkdir()
        for file in (INSTALLER / "desktop/panel").iterdir():
            if file.suffix in (".py", ".css", ".conf"):
                shutil.copyfile(file, panel / file.name)
                (panel / file.name).chmod(0o644)
        for session in (root / "usr/share/xsessions").glob("i3*.desktop"):
            session.unlink()
    for source, name in scripts.items():
        destination = root / name
        shutil.copyfile(INSTALLER / source, destination)
        destination.chmod(0o755)


def enable(root, choice, username):
    if choice == "plasma-wayland":
        manager = "sddm"
    else:
        manager = "lightdm"
        gtk = root / "etc/skel/.config/gtk-3.0"
        gtk.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / "etc/gtk-3.0/settings.ini", gtk / "settings.ini")
        with (root / "etc/pam.d/lightdm").open("a") as pam:
            pam.write("session required pam_elogind.so\n")
    with (root / "etc/rcS").open("a") as rc:
        rc.write("\n/etc/rc.desktop >/var/log/desktop.log 2>&1\n")
    with (root / "etc/inittab").open("a") as table:
        table.write("::respawn:/usr/local/bin/zackos-power --serve busybox\n")
        table.write(f"::once:/usr/bin/{manager}\n")
    home = root / "home" / username
    shutil.copytree(root / "etc/skel", home, dirs_exist_ok=True)
    home.chmod(0o700)
    os.chown(home, 1000, 1000)
    for path in home.rglob("*"):
        os.chown(path, 1000, 1000, follow_symlinks=False)
