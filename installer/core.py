#!/usr/bin/env python3
"""
ZackOS Installer - core logic shared by TUI and Manual front-ends.
Designed to run from within the booted live environment (real kernel,
real mount()/chroot() available - this is NOT the build sandbox).
"""
import configparser
from contextlib import contextmanager
import fcntl
import json
import math
import os
import re
import subprocess
import tempfile
import sys
from pathlib import Path
import urllib.request
import shutil

import accounts
from providers import musl, musl_desktop
from providers.profile import TILING_DESKTOPS, InstallerProfile
from providers.registry import validate_profile

TARGET = "/mnt/target"
INSTALL_LOCK = Path("/run/lock/zackos-install.lock")
OXWM = Path(__file__).resolve().parent / "desktop/oxwm"
DESKTOP_SHELL = "/nix/var/nix/profiles/default/bin/zsh"
NIX_CHANNEL = "/nix/var/nix/profiles/per-user/root/channels/nixpkgs"


class InstallError(Exception):
    pass


def log(msg):
    print(f"\033[1;36m==>\033[0m {msg}", flush=True)


def wait_for_network(host="cache.nixos.org", attempts=15, delay=2):
    """Wait for dhcpcd to set up DNS before asking Nix for packages."""
    import socket
    for attempt in range(1, attempts + 1):
        try:
            socket.getaddrinfo(host, 443)
            return True
        except socket.gaierror:
            log(f"Waiting for network/DNS to be ready ({attempt}/{attempts})...")
            import time
            time.sleep(delay)
    log(f"WARNING: network/DNS never became ready (tried to resolve {host}); "
        "package installs will likely fail.")
    return False


def run(cmd, check=True, input_text=None, capture=False, stdin=None):
    """Run a shell command, echoing it first (manual-mode transparency)."""
    if isinstance(cmd, list):
        printable = " ".join(cmd)
    else:
        printable = cmd
    log(f"$ {printable}")
    kwargs = {"stdin": stdin}
    if input_text is not None:
        kwargs["input"] = input_text.encode()
    if capture:
        kwargs["stdout"] = subprocess.PIPE
        kwargs["stderr"] = subprocess.STDOUT
    result = subprocess.run(cmd, shell=isinstance(cmd, str), **kwargs)
    if capture:
        out = result.stdout.decode(errors="replace")
        print(out)
    if check and result.returncode != 0:
        raise InstallError(f"Command failed ({result.returncode}): {printable}")
    return result


def disk_inventory():
    """Offer writable whole disks with no mounted, live-media or persistence volumes."""
    columns = "NAME,PATH,TYPE,SIZE,MODEL,SERIAL,MAJ:MIN,RO,LABEL,FSTYPE,MOUNTPOINTS"
    tree = json.loads(subprocess.check_output(["lsblk", "--json", "--bytes", "-o", columns]))

    def in_use(node):
        # An unmounted partition can still belong to an active RAID array or a mapped volume.
        return (node.get("ro") or node.get("label") == "ZACKPERSIST" or node.get("fstype") == "iso9660"
                or any(node.get("mountpoints") or [])
                or any(child.get("type") != "part" or in_use(child) for child in node.get("children", [])))

    disks = []
    for node in tree["blockdevices"]:
        if node["type"] != "disk" or not node["size"] or in_use(node):
            continue
        name = node["name"]
        if not re.fullmatch(r"(?:sd|vd|xvd|hd)[a-z]+|nvme[0-9]+n[0-9]+|mmcblk[0-9]+", name):
            continue
        seq = Path("/sys/class/block", name, "diskseq")
        try:
            try:
                sequence = seq.read_text().strip()
            except FileNotFoundError:
                # Older kernels lack diskseq. Verify the device is still present.
                seq.parent.stat()
                sequence = ""
        except OSError:
            # The device may have been unplugged while lsblk was running.
            continue
        identity = [node["maj:min"], node["size"], node["serial"] or "", sequence]
        fallback = "VirtIO disk" if name.startswith("vd") else "Storage disk"
        disks.append({"path": node["path"], "bytes": node["size"], "model": (node["model"] or "").strip() or fallback,
                      "identity": identity})
    return disks


def selected_disk(disk, identity):
    choice = next((d for d in disk_inventory() if d["path"] == disk), None)
    if choice is None or choice["identity"] != identity:
        raise InstallError("The selected disk changed or is in use. Select an available disk again.")
    return choice


EFI_ASSETS = Path("/usr/local/share/zackos-efi")
ESP_MIB = 260


def partition_path(disk, number):
    return f"{disk}{'p' if disk[-1].isdigit() else ''}{number}"


def partition_disk(disk, identity, efi=False):
    """Recheck the actual device immediately before writing its partition table."""
    selected_disk(disk, identity)
    run(["wipefs", "-a", disk])
    if efi:
        layout = f"label: gpt\nsize={ESP_MIB}MiB, type=U\ntype=L\n"
    else:
        layout = "label: dos\nstart=2048, type=83, bootable\n"
    run(["sfdisk", disk], input_text=layout)
    run(["udevadm", "settle", "--timeout=15"])
    return partition_path(disk, 2 if efi else 1)


def format_partition(part, label="ZACKROOT"):
    run(f"mke2fs -F -t ext4 -L {label} {part}")


@contextmanager
def mounted_target(part):
    os.makedirs(TARGET, exist_ok=True)
    run(f"mount {part} {TARGET}")
    # A root shell with umask 077 leaves LightDM locked out of /etc/lightdm.
    # Use the same defaults for system files whichever installer started us.
    previous = os.umask(0o022)
    try:
        yield
    finally:
        os.umask(previous)
        for d in ("dev/pts", "dev", "sys", "proc", "boot/efi"):
            run(f"umount -lf {TARGET}/{d}", check=False)
        run(f"umount -lf {TARGET}", check=False)


MEDIA_BASE = Path("/mnt/zackos-base")
MEDIA_DESKTOP = Path("/mnt/zackos-desktop")
MEDIA_INFO = MEDIA_DESKTOP / "usr/local/share/zackos-media"
SKIP_BASE_DIRS = ("proc", "sys", "dev", "tmp", "run", "mnt", "media")


def base_source():
    if MEDIA_BASE.is_mount():
        return MEDIA_BASE
    if "zackos.live=1" in Path("/proc/cmdline").read_text().split():
        raise InstallError("The base image is no longer mounted. Restart from the ZackOS installation media.")
    return Path("/")  # Legacy installations from a standalone LFS system.


def bundled_desktop(profile):
    return profile.libc == "glibc" and profile.desktop in TILING_DESKTOPS and MEDIA_DESKTOP.is_mount()


def check_oxwm():
    """Check the actual binary, base libraries and supplied Lua before erasing a disk."""
    for name in ("oxwm.1", "oxwm-manual.desktop", "oxwm.lua", "LICENSE", "LICENSE.lua",
                 "../login/zackos-oxwm.desktop"):
        if not (OXWM / name).is_file():
            raise InstallError("The OxWM package is incomplete. Check the installation media.")
    try:
        subprocess.run([OXWM / "oxwm", "--validate", OXWM / "config.lua"],
                       env={**os.environ, "HOME": "/root"}, check=True, capture_output=True, timeout=15)
    except (OSError, subprocess.SubprocessError) as exc:
        raise InstallError("Cannot start OxWM or load its configuration. Check the installation media.") from exc


def desktop_profile():
    """Verify the offline package metadata before erasing the destination."""
    try:
        profile = (MEDIA_INFO / "profile").read_text().strip()
        registration = MEDIA_INFO / "registration"
        if (re.fullmatch(r"/nix/store/[a-z0-9]{32}-[A-Za-z0-9+._?-]+", profile)
                and (MEDIA_DESKTOP / profile.lstrip("/")).is_dir()
                and registration.is_file() and registration.stat().st_size):
            return profile
    except (OSError, UnicodeError) as exc:
        raise InstallError(f"Cannot read the offline desktop on the installation media: {exc}") from exc
    raise InstallError("The offline desktop on the installation media is incomplete. Check the ISO and try again.")


def check_capacity(info, bundled, efi=False):
    base = base_source()
    sources = [str(base)]
    if bundled:
        sources.append(str(MEDIA_DESKTOP / "nix/store"))
    # Skip the live mounts at the top level. A package can have its own dev/ or run/.
    # Even a one-byte file gets a whole block on ext4. Count each hard link to be safe.
    prune = [arg for name in SKIP_BASE_DIRS for arg in ("-path", str(base / name), "-prune", "-o")]
    sizes = subprocess.check_output(["find", *sources, "-xdev", *prune, "-printf", r"%s\n"]).splitlines()
    blocks = sum(max(1, (int(size) + 4095) // 4096) for size in sizes)
    # Tiny files can use up the inodes first. The default is one per 16 KiB.
    needed = max(blocks * 4096, len(sizes) * 16384) * 1.15
    if efi:
        needed += ESP_MIB * 1024**2
    if info["bytes"] < needed:
        tenths = math.ceil(needed * 10 / 1024**3)
        raise InstallError(f"The selected disk needs at least {tenths / 10:.1f} GiB for this system.")


def copy_system(exclude_extra=None):
    # Copying the live overlay would put the live account and its password on disk.
    source = base_source()
    excludes = [*SKIP_BASE_DIRS, "root/persist_test.txt"]
    excludes.extend(name.lstrip("/") for name in (exclude_extra or ()))
    log("Copying the base system to the target disk...")
    pack = ["tar", "--one-file-system", *("--exclude=./" + name for name in excludes),
            "-C", str(source), "-cpf", "-", "."]
    with subprocess.Popen(pack, stdout=subprocess.PIPE) as reader:
        try:
            run(["tar", "-C", TARGET, "-xpf", "-"], stdin=reader.stdout)
        finally:
            reader.stdout.close()
        if reader.wait():
            raise InstallError("Could not read the base system from the installation media")
    for name in SKIP_BASE_DIRS:
        (Path(TARGET) / name).mkdir(exist_ok=True)
    (Path(TARGET) / "tmp").chmod(0o1777)
    if source == MEDIA_BASE:
        payload = Path(__file__).resolve().parent
        shutil.copytree(payload, Path(TARGET, "usr/local/lib/zackos-installer"), dirs_exist_ok=True,
                        symlinks=True, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        shutil.copy2(payload / "zackinstall", Path(TARGET, "usr/local/bin/zackinstall"))


def _copy_desktop_store(source, target):
    # Copy the store in one go. Some hard links cross package boundaries.
    store = target.stat()
    try:
        subprocess.run(["cp", "-a", f"{source}/.", f"{target}/"], check=True)
    finally:
        # cp -a can change the store directory's owner and mode, even on a partial copy.
        os.chown(target, store.st_uid, store.st_gid)
        target.chmod(store.st_mode & 0o7777)


def populate_desktop(profile):
    log("Copying the desktop packages from the installation media...")
    _copy_desktop_store(MEDIA_DESKTOP / "nix/store", Path(TARGET, "nix/store"))
    if chroot_run("true").returncode:
        raise InstallError("Could not enter the target system")
    nix = "/root/.nix-profile/bin/"
    with (MEDIA_INFO / "registration").open("rb") as registration:
        run(["chroot", TARGET, nix + "nix-store", "--load-db"], stdin=registration)
    run(["chroot", TARGET, nix + "nix-env", "--profile", "/nix/var/nix/profiles/per-user/root/profile",
         "--set", profile])


def chroot_run(cmd):
    """Run a command inside the target chroot with proc/sys/dev bind-mounted."""
    for src, dst in (("/proc", "proc"), ("/sys", "sys"), ("/dev", "dev")):
        dst_path = os.path.join(TARGET, dst)
        if not os.path.ismount(dst_path):
            run(["mount", "--bind", src, dst_path])
    # A bind mount of /dev skips /dev/pts. Without it nix-env can't open a pty,
    # and retrying the download won't fix shit.
    os.makedirs(os.path.join(TARGET, "dev/pts"), exist_ok=True)
    if not os.path.ismount(os.path.join(TARGET, "dev/pts")):
        run(["mount", "--bind", "/dev/pts", os.path.join(TARGET, "dev/pts")])
    # dhcpcd can finish after we copy the base. Give the chroot the live system's
    # current nameservers before running anything that might need DNS.
    try:
        shutil.copyfile("/etc/resolv.conf", os.path.join(TARGET, "etc/resolv.conf"))
    except OSError:
        pass
    full = f"chroot {TARGET} /bin/bash -c \"{cmd}\""
    result = run(full, check=False)
    return result


def block_id(part, field):
    value = subprocess.check_output(["blkid", "-s", field, "-o", "value", part], text=True).strip()
    if not re.fullmatch(r"[0-9a-fA-F-]+", value):
        raise InstallError(f"Cannot read {field} from {part}")
    return value


def efi_image_builder():
    tool = shutil.which("grub-mkstandalone")
    if tool:
        return Path(tool)
    # The LFS image exposes the Nix GRUB sbin directory through individual links.
    install = Path(shutil.which("grub-install") or "/usr/local/sbin/grub-install")
    return install.resolve().parents[1] / "bin/grub-mkstandalone"


def bios_grub_install():
    # The live system may expose Nix's grub-install only through this link.
    path = shutil.which("grub-install") or "/usr/local/sbin/grub-install"
    if not Path(path).is_file() or not os.access(path, os.X_OK):
        raise InstallError("The installation media is missing the BIOS version of grub-install.")
    return path


def install_bootloader(disk, part, label="ZACKROOT", esp=None):
    log("Installing GRUB bootloader...")
    if esp:
        boot = Path(TARGET, "boot")
        loader = boot / "efi/EFI/BOOT"
        loader.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory() as folder:
            config = Path(folder, "grub.cfg")
            config.write_text(
                f"search --no-floppy --fs-uuid --set=root {block_id(part, 'UUID')}\n"
                "configfile /boot/grub/grub.cfg\n")
            run([str(efi_image_builder()), "-d", str(EFI_ASSETS / "x86_64-efi"),
                 "-O", "x86_64-efi", "--locales=", "--fonts=",
                 "--modules=part_gpt part_msdos fat ext2 search_fs_uuid",
                 "-o", str(loader / "BOOTX64.EFI"), f"boot/grub/grub.cfg={config}"])
        fonts = boot / "grub/fonts"
        fonts.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(EFI_ASSETS / "unicode.pf2", fonts / "unicode.pf2")
        write_grub_cfg(part, label)
        return
    run([bios_grub_install(), "--target=i386-pc", f"--boot-directory={TARGET}/boot",
         "--modules=part_msdos ext2 biosdisk", disk])
    write_grub_cfg(part, label)


def write_grub_cfg(part, label="ZACKROOT"):
    """Write GRUB entries with a text fallback if the splash can't load."""
    boot_dir = os.path.join(TARGET, "boot")
    kernels = sorted(
        f for f in os.listdir(boot_dir) if f.startswith("vmlinuz-")
    )
    if not kernels:
        raise InstallError("No kernel found in /boot on target - cannot write grub.cfg")
    kernel = kernels[-1]

    run("sync", check=False)

    # GRUB finds /boot by filesystem UUID. The installed kernel has no initramfs,
    # so it needs the PARTUUID straight off the partition table for root=.
    fs_uuid = block_id(part, "UUID")
    partuuid = block_id(part, "PARTUUID")

    grub_dir = os.path.join(TARGET, "boot/grub")
    os.makedirs(grub_dir, exist_ok=True)
    branding = Path(__file__).with_name("branding")
    for asset in ("splash.cfg", "splash.png"):
        shutil.copyfile(branding / asset, Path(grub_dir) / asset)
    shutil.copytree(branding / "grub", Path(grub_dir) / "zackos", dirs_exist_ok=True)
    logo_dir = Path(TARGET, "usr/share/pixmaps")
    logo_dir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(branding / "zackos.svg", logo_dir / "zackos.svg")
    graphical = any((Path(TARGET) / file).is_file() for file in ("etc/lightdm/lightdm.conf", "etc/sddm.conf"))
    boot_args = ""
    if graphical and not (Path(TARGET) / "lib/ld-musl-x86_64.so.1").is_symlink():
        boot_args = " quiet loglevel=3 init=/usr/local/lib/zackos-installer/boot/installed-init"
    # With nomodeset, simpledrm needs GRUB's framebuffer even when BusyBox starts the desktop.
    graphics_handoff = "    set gfxpayload=keep\n" if graphical else ""
    recovery = ""
    sulogin = Path(TARGET, "usr/sbin/sulogin")
    if sulogin.is_file() and os.access(sulogin, os.X_OK):
        recovery = f"""
menuentry "Recovery shell" {{
    linux /boot/{kernel} $zack_video root=PARTUUID={partuuid} ro single console=ttyS0,115200 console=tty0
}}
"""
    cfg = f"""# ZackOS boot menu.
set timeout=5
set default=0

insmod part_msdos
insmod part_gpt
insmod ext2
search --no-floppy --fs-uuid --set=root {fs_uuid}
terminal_output console
source /boot/grub/splash.cfg

menuentry "Start ZackOS" {{
{graphics_handoff}    linux /boot/{kernel} $zack_video root=PARTUUID={partuuid} ro{boot_args} console=tty0 console=ttyS0,115200
}}
{recovery}"""
    with open(os.path.join(grub_dir, "grub.cfg"), "w") as f:
        f.write(cfg)

def write_fstab(part, label="ZACKROOT", esp=None):
    fstab_path = os.path.join(TARGET, "etc/fstab")
    with open(fstab_path, "w") as f:
        # SysV's mountvirtfs needs these entries. Leave one out and a read-only
        # root can stop the boot before there's even a login prompt.
        f.write(f"UUID={block_id(part, 'UUID')}  /  ext4  defaults  1  1\n")
        if esp:
            f.write(f"PARTUUID={block_id(esp, 'PARTUUID')} /boot/efi vfat umask=0077 0 0\n")
        f.write("proc  /proc  proc  nosuid,noexec,nodev  0  0\n")
        f.write("sysfs /sys   sysfs nosuid,noexec,nodev  0  0\n")
        f.write("devpts /dev/pts devpts gid=5,mode=620 0 0\n")
        f.write("tmpfs /run   tmpfs defaults 0 0\n")
        f.write("devtmpfs /dev devtmpfs mode=0755,nosuid 0 0\n")
        f.write("tmpfs /dev/shm tmpfs nosuid,nodev 0 0\n")
        f.write("cgroup2 /sys/fs/cgroup cgroup2 nosuid,noexec,nodev 0 0\n")


def set_hostname(hostname):
    with open(os.path.join(TARGET, "etc/hostname"), "w") as f:
        f.write(hostname + "\n")
    hosts_path = os.path.join(TARGET, "etc/hosts")
    with open(hosts_path, "w") as f:
        f.write(f"127.0.0.1 localhost\n127.0.1.1 {hostname}\n")


def set_password(username, password):
    if any(ch in password for ch in "\n\r"):
        raise InstallError("Passwords must fit on one line")
    run(["chroot", TARGET, "chpasswd"], input_text=f"{username}:{password}\n")


def set_root_password(password):
    set_password("root", password)


def create_user(username, password, use_wheel=True, shell="/bin/bash"):
    run(["chroot", TARGET, "useradd", "-m", "-s", shell, "--", username])
    set_password(username, password)
    if use_wheel:
        run(["chroot", TARGET, "groupadd", "-f", "wheel"])
        run(["chroot", TARGET, "usermod", "-aG", "wheel", "--", username])


def write_profile(profile):
    """Persist the exact LFS composition selected by the user."""
    path = os.path.join(TARGET, "etc/zackos")
    os.makedirs(path, exist_ok=True)
    with open(os.path.join(path, "profile.toml"), "w") as f:
        f.write(profile.to_toml())
    log(f"Wrote ZackOS profile: {profile.to_dict()}")


def fetch_tiling_packages():
    # A failed fetch has to stop the install. Otherwise we can say
    # "Install complete!" on a desktop with no Xorg.
    wait_for_network()
    log("Installing Xorg, desktop applications and input drivers via Nix "
        "(needs network access)...")
    export = (
        f"export PATH=/root/.nix-profile/bin:/nix/var/nix/profiles/default/bin:$PATH; "
        f"export HOME=/root; export NIX_PATH=nixpkgs={NIX_CHANNEL}; "
    )
    # i3 and OxWM use the live image's package list. Xorg picks up
    # the KMS driver on its own, even on a plain QEMU VGA card.
    names = (Path(__file__).resolve().parent / "desktop/i3-packages").read_text().split()
    packages = ["nixpkgs." + name for name in names]
    ok = False
    for attempt in range(1, 4):
        result = chroot_run(export + "NIXPKGS_ALLOW_UNSUPPORTED_SYSTEM=1 nix-env -iA "
                             + " ".join(packages))
        if result.returncode == 0:
            ok = True
            break
        log(f"nix-env install attempt {attempt}/3 failed, retrying...")
    if not ok:
        raise InstallError(
            "Failed to install the Xorg desktop package set after 3 attempts - "
            "check network connectivity inside the chroot (see wait_for_network)."
        )
    # Nix build hooks use <(...), which Bash opens through /dev/fd.
    panel = chroot_run(export + "if ! test -e /dev/fd; then ln -s /proc/self/fd /dev/fd; fi; "
                       "nix-env -f /usr/local/lib/zackos-installer/desktop/panel/runtime.nix -i")
    if panel.returncode:
        raise InstallError("Failed to install the ZackOS panel and application launcher")


def install_wm(choice, bundled=False):
    if choice == "plasma-x11":
        return install_plasma_x11()
    if choice == "none":
        log("Skipping WM install (console-only system).")
        return

    if choice not in TILING_DESKTOPS:
        raise InstallError(f"Unknown desktop: {choice}")
    if not bundled:
        fetch_tiling_packages()
    tools = ["xterm", "urxvt", "dmenu", "dmenu_run", "startx", "Xorg", "xauth", "xrdb",
             "i3lock", "feh", "scrot", "xdotool", "xclip", "kitty", "firefox", "thunar",
             "zsh", "fastfetch", "zackos-panel"]
    if choice == "i3":
        tools.extend(["i3", "i3bar", "i3status"])
    link_nix_bins(tools, require_all=True)
    configure_tiling_session(choice)
    configure_lightdm(f"zackos-{choice}")
    register_nix_fonts()
    write_xinitrc(choice)
    write_tiling_config(choice)


def configure_dbus():
    target = Path(TARGET)
    profile = "/nix/var/nix/profiles/default"
    dbus = target / "etc/dbus-1"
    dbus.mkdir(parents=True, exist_ok=True)
    for bus in ("session", "system"):
        name = bus + ".conf"
        dest = dbus / name
        if not dest.exists():
            # The packaged file includes /etc/dbus-1/<bus>.conf. Put it there verbatim
            # and D-Bus ends up including the same file over and over.
            config = subprocess.check_output(
                ["chroot", TARGET, "cat", f"{profile}/share/dbus-1/{name}"], text=True
            )
            dest.write_text("".join(line for line in config.splitlines(True)
                                    if f">/etc/dbus-1/{name}</include>" not in line))
    (target / "var/lib/dbus").mkdir(parents=True, exist_ok=True)
    subprocess.run(["chroot", TARGET, f"{profile}/bin/dbus-uuidgen", "--ensure"], check=True)
    service = target / "usr/local/sbin/zackos-dbus"
    service.write_text(
        "#!/bin/sh\nset -eu\nmkdir -p /run/dbus\n"
        f"ln -sfn {profile} /run/opengl-driver\n"
        f"exec {profile}/bin/dbus-daemon --system --nofork --nopidfile\n"
    )
    service.chmod(0o755)


def prepare_x11_session():
    target = Path(TARGET)
    (target / "tmp").chmod(0o1777)
    (target / "root").chmod(0o700)
    (target / "etc/shadow").chmod(0o600)
    configure_xorg()
    configure_dbus()


def configure_tiling_session(choice, *, native=False):
    target = Path(TARGET)
    profile = "/usr" if native else "/nix/var/nix/profiles/default"
    if not native:
        prepare_x11_session()
    command = "/usr/local/bin/oxwm" if choice == "oxwm" else "i3"
    session = target / "etc/X11/zackos-session"
    session.parent.mkdir(parents=True, exist_ok=True)
    launcher = "/usr/local/lib/zackos-audio " if native else ""
    session.write_text(
        "#!/bin/sh\n"
        f"export PATH={profile}/bin:/usr/local/bin:/usr/bin:/bin\n"
        f"export XDG_DATA_DIRS={profile}/share:/usr/local/share:/usr/share\n"
        "export LANG=C.UTF-8\n"
        'mkdir -p "${XDG_CACHE_HOME:-$HOME/.cache}"\n'
        "xrdb -nocpp -merge /etc/X11/zackos.Xresources\n"
        '[ ! -r "$HOME/.Xresources" ] || xrdb -merge "$HOME/.Xresources"\n'
        f'export XDG_CURRENT_DESKTOP={choice}\n'
        f'if [ "$#" -eq 0 ]; then set -- {command}; fi\n'
        f'exec dbus-run-session -- {launcher}"$@"\n'
    )
    session.chmod(0o755)


def configure_lightdm(session_name, *, native=False):
    target = Path(TARGET)
    src = Path(__file__).with_name("desktop") / "login"
    profile = "/nix/var/nix/profiles/default"
    conf = target / "etc/lightdm/lightdm.conf"
    conf.parent.mkdir(parents=True, exist_ok=True)
    settings = (src / "lightdm.conf").read_text().replace("@SESSION@", session_name)
    if native:
        settings = settings.replace(profile, "/usr").replace("/usr/bin/Xorg", "/usr/libexec/Xorg")
    conf.write_text(settings)
    # Only touch LightDM's PAM files. Console login has its own rules.
    files = {
        "lightdm-gtk-greeter.conf": "etc/lightdm/lightdm-gtk-greeter.conf",
        "users.conf": "etc/lightdm/users.conf",
        "lightdm.pam": "etc/pam.d/lightdm",
        "lightdm-greeter.pam": "etc/pam.d/lightdm-greeter",
        f"{session_name}.desktop": f"usr/share/xsessions/{session_name}.desktop",
        "avatar.png": "usr/share/pixmaps/zackos-avatar.png",
    }
    for name, destination in files.items():
        path = target / destination
        path.parent.mkdir(parents=True, exist_ok=True)
        if native and name.endswith(".desktop"):
            path.write_text((src / name).read_text().replace(profile, "/usr"))
        else:
            shutil.copyfile(src / name, path)
        path.chmod(0o644)
    if native:
        profile = "/usr"
    wrapper = target / "etc/lightdm/zackos-greeter"
    wrapper.write_text(
        "#!/bin/sh\n"
        f"export XDG_DATA_DIRS={profile}/share:/usr/local/share:/usr/share\n"
        'exec "$@"\n'
    )
    wrapper.chmod(0o755)
    if native:
        musl_desktop.prepare_greeter(target, "lightdm")
    elif subprocess.run(["chroot", TARGET, "id", "-u", "lightdm"], capture_output=True).returncode:
        run(["chroot", TARGET, "useradd", "--system", "--user-group", "--no-create-home",
             "--home-dir", "/var/lib/lightdm", "--shell", "/usr/sbin/nologin", "lightdm"])
    if not native:
        run(["chroot", TARGET, "install", "-d", "-m", "0750", "-o", "lightdm", "-g", "lightdm",
             "/var/lib/lightdm", "/var/lib/lightdm/.config", "/var/lib/lightdm/.config/gtk-3.0"])
    (target / "var/lib/lightdm-data").mkdir(mode=0o755, exist_ok=True)
    css = target / "var/lib/lightdm/.config/gtk-3.0/gtk.css"
    shutil.copyfile(src / "greeter.css", css)
    css.chmod(0o644)
    if native:
        return
    # The LFS bus looks in /etc for the policy Nix put in the profile.
    policy = target / "etc/dbus-1/system.d/org.freedesktop.DisplayManager.conf"
    policy.parent.mkdir(parents=True, exist_ok=True)
    if not os.path.lexists(policy):
        policy.symlink_to(profile + "/share/dbus-1/system.d/" + policy.name)


def install_plasma_x11():
    """Install KDE Plasma and the Xorg libinput driver."""
    wait_for_network()
    export = (f"export PATH=/root/.nix-profile/bin:/nix/var/nix/profiles/default/bin:$PATH; "
              f"export HOME=/root; export NIX_PATH=nixpkgs={NIX_CHANNEL}; " )
    # One big nix-env call can eat all 4 GiB in the live VM. Running it in
    # batches lets the evaluator drop that memory between calls.
    groups = {
        "X11": ("xorg-server", "xinit", "xauth", "xf86-input-libinput", "mesa", "libglvnd", "dbus", "elogind"),
        "login and fonts": ("lightdm", "lightdm-gtk-greeter", "linux-pam", "adwaita-icon-theme", "dejavu_fonts", "inter"),
        "Plasma workspace": ("kdePackages.plasma-desktop", "kdePackages.plasma-workspace", "kdePackages.kwin-x11",
                             "kdePackages.kactivitymanagerd", "kdePackages.kded", "kdePackages.kservice"),
        "Plasma appearance": ("kdePackages.breeze", "kdePackages.breeze-icons", "kdePackages.plasma-integration",
                              "kdePackages.qqc2-desktop-style"),
        "KDE applications": ("kdePackages.systemsettings", "kdePackages.dolphin", "kdePackages.konsole"),
        "terminal tools": ("rxvt-unicode", "kitty", "zsh", "fastfetch"),
    }
    for group, names in groups.items():
        log(f"Installing {group}")
        attributes = " ".join("nixpkgs." + name for name in names)
        result = chroot_run(export + "NIXPKGS_ALLOW_UNSUPPORTED_SYSTEM=1 nix-env -iA " + attributes)
        if result.returncode:
            raise InstallError(f"Failed to install {group} for KDE Plasma X11 (exit {result.returncode})")
    link_nix_bins(["startx", "Xorg", "xauth", "urxvt", "startplasma-x11", "kwin_x11", "plasmashell", "konsole", "dolphin"], require_all=True)
    register_nix_fonts()
    prepare_x11_session()
    copy_plasma_defaults()
    desktop = Path(__file__).with_name("desktop") / "plasma"
    target = Path(TARGET)
    session = target / "etc/X11/zackos-session"
    shutil.copyfile(desktop / "session.sh", session)
    session.chmod(0o755)
    configure_desktop_terminal()
    configure_lightdm("zackos-plasma")
    write_xinitrc("plasma-x11")


def copy_plasma_defaults():
    desktop = Path(__file__).with_name("desktop") / "plasma"
    # Copying the directory modes too could leave all of /usr/share private.
    for name, destination in (("share", "usr/share"), ("config", "etc/xdg")):
        folder = desktop / name
        copy_desktop_defaults({file.relative_to(desktop.parent): [Path(destination) / file.relative_to(folder)]
                               for file in folder.rglob("*") if file.is_file()})


def register_nix_fonts():
    """Show fontconfig where Nix put the fonts so dmenu can find DejaVu Sans Mono."""
    conf_dir = os.path.join(TARGET, "etc/fonts/conf.d")
    os.makedirs(conf_dir, exist_ok=True)
    with open(os.path.join(conf_dir, "00-nix-fonts.conf"), "w") as f:
        f.write(
            '<?xml version="1.0"?>\n'
            '<!DOCTYPE fontconfig SYSTEM "fonts.dtd">\n'
            '<fontconfig>\n'
            '  <dir>/nix/var/nix/profiles/default/share/fonts</dir>\n'
            '</fontconfig>\n'
        )
    chroot_run("fc-cache -f")


def configure_xorg():
    """Use Xorg modesetting and libinput hotplug on all VM display adapters."""
    target = Path(TARGET)
    profile = "/nix/var/nix/profiles/default"
    # The inherited image can contain the old fixed evdev configuration.
    (target / "etc/X11/xorg.conf").unlink(missing_ok=True)
    xorg = target / "etc/X11/xorg.conf.d"
    xorg.mkdir(parents=True, exist_ok=True)
    (xorg / "20-nix-modules.conf").write_text(
        f'Section "Files"\n ModulePath "{profile}/lib/xorg/modules"\nEndSection\n'
    )
    (xorg / "40-libinput.conf").write_text(
        'Section "InputClass"\n Identifier "event devices"\n'
        ' MatchDevicePath "/dev/input/event*"\n Driver "libinput"\nEndSection\n'
    )
    rules = target / "etc/udev/rules.d/70-zackos-render.rules"
    rules.parent.mkdir(parents=True, exist_ok=True)
    rules.write_text('SUBSYSTEM=="drm", KERNEL=="renderD*", GROUP="render", MODE="0660"\n')


def write_xinitrc(choice="i3"):
    """Set up the selected X11 session for the new account."""
    content = "#!/bin/sh\nexec /etc/X11/zackos-session\n"
    for rel in ("etc/skel/.xinitrc", "root/.xinitrc"):
        path = os.path.join(TARGET, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f: f.write(content)
        os.chmod(path, 0o755)
    if choice == "plasma-x11":
        helper = os.path.join(TARGET, "root/start-kde.sh")
        with open(helper, "w") as f:
            f.write("""#!/bin/sh
set -eu
profile=/nix/var/nix/profiles/default
export PATH="$profile/bin:/usr/local/bin:/usr/bin:/bin"
exec "$profile/bin/startx" "$HOME/.xinitrc" -- "$profile/bin/Xorg" :0 vt7 -nolisten tcp
""")
        os.chmod(helper, 0o755)

def copy_desktop_defaults(files):
    desktop = Path(__file__).with_name("desktop")
    for name, destinations in files.items():
        for destination in destinations:
            path = Path(TARGET, destination)
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(desktop / name, path)
            path.chmod(0o644)


def configure_desktop_terminal(*, native=False):
    copy_desktop_defaults({
        "terminal/kitty.conf": ["etc/skel/.config/kitty/kitty.conf"],
        "terminal/zprofile": ["etc/skel/.zprofile"],
        "terminal/zshrc": ["etc/skel/.zshrc"],
        "terminal/fastfetch.jsonc": ["etc/xdg/fastfetch/config.jsonc", "etc/skel/.config/fastfetch/config.jsonc"],
        "terminal/logo.txt": ["usr/share/zackos/fastfetch-logo.txt"],
    })
    # Fastfetch reads Kitty's version here before falling back to a terminal query.
    kitty_lib = Path(TARGET, "usr/lib/kitty")
    if not native and not os.path.lexists(kitty_lib):
        kitty_lib.symlink_to("/nix/var/nix/profiles/default/lib/kitty")

    shells = Path(TARGET, "etc/shells")
    known = shells.read_text().splitlines() if shells.exists() else ["/bin/sh", "/bin/bash"]
    shell = "/bin/zsh" if native else DESKTOP_SHELL
    if shell not in known:
        shells.write_text("\n".join([*known, shell, ""]))
    release = Path(TARGET, "etc/os-release")
    if not os.path.lexists(release):
        release.write_text('NAME=ZackOS\nPRETTY_NAME=ZackOS\nID=zackos\n'
                           'HOME_URL="https://github.com/zackmsa777-a11y/Zackos"\n')


def write_tiling_config(choice, *, native=False):
    files = {
        "Xresources": ["etc/X11/zackos.Xresources"],
        "orbit.png": ["usr/share/backgrounds/zackos/orbit.png"],
    }
    if choice == "oxwm":
        program = Path(TARGET, "usr/local/bin/oxwm")
        program.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile((musl.PAYLOAD if native else OXWM) / "oxwm", program)
        program.chmod(0o755)
        files.update({
            "oxwm/config.lua": ["etc/skel/.config/oxwm/config.lua", "root/.config/oxwm/config.lua"],
            "oxwm/oxwm.1": ["usr/local/share/man/man1/oxwm.1"],
            "oxwm/oxwm-manual.desktop": ["usr/local/share/applications/oxwm-manual.desktop"],
            "oxwm/LICENSE": ["usr/local/share/doc/oxwm/LICENSE"],
            "oxwm/LICENSE.lua": ["usr/local/share/doc/oxwm/LICENSE.lua"],
            "oxwm/oxwm.lua": ["usr/local/share/oxwm/oxwm.lua"],
        })
    else:
        files.update({
            "i3.conf": ["etc/i3/config", "etc/skel/.config/i3/config", "root/.config/i3/config"],
            "i3status.conf": ["etc/zackos/i3status.conf"],
        })
    copy_desktop_defaults(files)
    configure_desktop_terminal(native=native)
    gtk = Path(TARGET, "etc/gtk-3.0/settings.ini")
    gtk.parent.mkdir(parents=True, exist_ok=True)
    settings = configparser.ConfigParser(interpolation=None)
    settings.read(gtk)
    if not settings.has_section("Settings"):
        settings.add_section("Settings")
    settings["Settings"].update({
        "gtk-application-prefer-dark-theme": "true",
        "gtk-theme-name": "Adwaita-dark",
        "gtk-icon-theme-name": "Adwaita",
    })
    with gtk.open("w") as output:
        settings.write(output)


def link_nix_bins(names, require_all=False):
    """Link tools from both bin/ and sbin/. Different Nix builds put runit in different places."""
    nix_store = os.path.join(TARGET, "nix/store")
    if not os.path.isdir(nix_store):
        raise InstallError("Nix store is missing; cannot install provider binaries")
    destinations = {
        "bin": os.path.join(TARGET, "usr/local/bin"),
        "sbin": os.path.join(TARGET, "usr/local/sbin"),
    }
    found = set()
    for directory in destinations.values():
        os.makedirs(directory, exist_ok=True)
    for entry in os.listdir(nix_store):
        for subdir, destination in destinations.items():
            source_dir = os.path.join(nix_store, entry, subdir)
            if not os.path.isdir(source_dir):
                continue
            for name in names:
                candidate = os.path.join(source_dir, name)
                if os.path.isfile(candidate) or os.path.islink(candidate):
                    link_path = os.path.join(destination, name)
                    # Two packages can ship the same command, like urxvt. Use lexists()
                    # so we don't follow an absolute link into the live ISO's /nix.
                    if not os.path.lexists(link_path):
                        os.symlink(f"/nix/store/{entry}/{subdir}/{name}", link_path)
                    found.add(name)
    missing = sorted(set(names) - found)
    if missing and require_all:
        raise InstallError("Provider binaries were not found in the Nix store: " + ", ".join(missing))
    if missing:
        log("Optional provider binaries unavailable: " + ", ".join(missing))


def repair_sysv_console():
    """Guarantee a usable local + serial login on the sysvinit path."""
    path = os.path.join(TARGET, "etc/inittab")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    old = open(path).read() if os.path.exists(path) else ""
    lines = [line for line in old.splitlines() if not line.startswith(("id:", "1:2345:", "S0:2345:"))]
    lines += ["id:3:initdefault:",
              "1:2345:respawn:/sbin/agetty --noclear tty1 38400 linux",
              "S0:2345:respawn:/sbin/agetty -L 115200 ttyS0 vt100"]
    with open(path, "w") as f: f.write("\n".join(lines) + "\n")
    prof = os.path.join(TARGET, "etc/profile")
    with open(prof, "a") as f:
        f.write('\nexport PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:${PATH}"\n')


def install_init(choice, part=None, bundled=False):
    # Both init systems expect sulogin here. Some images only have the Nix copy.
    sulogin = Path(TARGET, "usr/sbin/sulogin")
    if not os.path.lexists(sulogin):
        for tool in Path(TARGET, "nix/store").glob("*-util-linux*-login/bin/sulogin"):
            if tool.is_file() and not tool.is_symlink() and os.access(tool, os.X_OK):
                sulogin.symlink_to(os.path.relpath(tool, sulogin.parent))
                break
    graphical_login = (Path(TARGET) / "etc/lightdm/lightdm.conf").is_file()
    desktop_bus = (Path(TARGET) / "usr/local/sbin/zackos-dbus").is_file()
    display_command = "/usr/local/lib/zackos-installer/desktop/zackos-display"
    if choice == "sysvinit":
        repair_sysv_console()
        with (Path(TARGET) / "etc/inittab").open("a") as inittab:
            if desktop_bus:
                inittab.write("db:2345:respawn:/usr/local/sbin/zackos-dbus\n")
            if graphical_login:
                inittab.write(f"xd:2345:respawn:{display_command}\n")
        log("Keeping sysvinit with explicit tty1/ttyS0 getty configuration.")
        return
    if choice != "runit":
        raise InstallError(f"Init provider {choice!r} is not implemented yet")

    log("Installing runit with explicit stage/service wiring...")
    export = (
        f"export PATH=/root/.nix-profile/bin:/nix/var/nix/profiles/default/bin:$PATH; "
        f"export HOME=/root; export NIX_PATH=nixpkgs={NIX_CHANNEL}; "
    )
    if not bundled:
        chroot_run(export + "nix-env -iA nixpkgs.runit")
    link_nix_bins(["runit", "runit-init", "runsvdir", "runsv", "sv", "chpst", "svlogd"], require_all=True)

    etc_runit = os.path.join(TARGET, "etc/runit")
    service_dir = os.path.join(TARGET, "etc/service")
    os.makedirs(etc_runit, exist_ok=True)
    os.makedirs(service_dir, exist_ok=True)

    shutil.copyfile(Path(__file__).with_name("boot") / "runit-stage1", Path(etc_runit) / "1")
    # runsvdir looks up runsv by name. If it says "file does not exist" and
    # the service script is right there, check the PATH we gave PID 1.
    runit_path_export = "export PATH=/usr/local/bin:/usr/local/sbin:/bin:/sbin:/usr/bin:/usr/sbin\n"
    # SysV normally starts udevd for us. Under runit we need it early enough
    # for Xorg to see the mouse and keyboard. The supervised copy takes over below.
    stage2_lines = (
        "#!/bin/sh\n"
        + runit_path_export
        + "if [ -x /usr/sbin/udevd ]; then\n"
        "  /usr/sbin/udevd --daemon 2>/dev/null &\n"
        "  udevadm trigger 2>/dev/null || true\n"
        "  udevadm settle --timeout=10 2>/dev/null || true\n"
        "fi\n"
        "if grep -qs ' /boot/efi ' /etc/fstab; then mountpoint -q /boot/efi || mount /boot/efi; fi\n"
        "exec /usr/local/bin/runsvdir -P /etc/service\n"
    )
    with open(os.path.join(etc_runit, "2"), "w") as f:
        f.write(stage2_lines)
    # Stop the services before pulling their filesystems out from under them.
    with open(os.path.join(etc_runit, "3"), "w") as f:
        f.write("#!/bin/sh\n" + runit_path_export +
                "sv -w 5 force-stop /etc/service/* 2>/dev/null || true\n"
                "/sbin/killall5 -15 2>/dev/null || true\nsleep 1\n"
                "/sbin/killall5 -9 2>/dev/null || true\n"
                "swapoff -a 2>/dev/null || true\nsync\n"
                "umount -a -r -t noproc,sysfs,devtmpfs,tmpfs 2>/dev/null || true\n"
                "mount -n -o remount,ro /\nsync\n")
    for fname in ("1", "2", "3"):
        os.chmod(os.path.join(etc_runit, fname), 0o755)

    # Same layout as Void. Unlink a service in /etc/service to disable it.
    # Its run script stays put in /etc/sv.
    sv_dir = os.path.join(TARGET, "etc/sv")
    os.makedirs(sv_dir, exist_ok=True)

    def write_service(name, command, log=False):
        """Enable a runit service and optionally send its output to svlogd."""
        template_dir = os.path.join(sv_dir, name)
        os.makedirs(template_dir, exist_ok=True)
        with open(os.path.join(template_dir, "run"), "w") as f:
            f.write("#!/bin/sh\nexec 2>&1\nexec " + command + "\n")
        os.chmod(os.path.join(template_dir, "run"), 0o755)
        if log:
            log_dir = os.path.join(template_dir, "log")
            os.makedirs(log_dir, exist_ok=True)
            with open(os.path.join(log_dir, "run"), "w") as f:
                f.write(
                    "#!/bin/sh\n"
                    "exec 2>&1\n"
                    f"[ -d /var/log/{name} ] || install -m755 -d /var/log/{name}\n"
                    f"exec /usr/local/bin/svlogd -tt /var/log/{name}\n"
                )
            os.chmod(os.path.join(log_dir, "run"), 0o755)
        link_path = os.path.join(service_dir, name)
        if os.path.islink(link_path):
            os.remove(link_path)
        elif os.path.isdir(link_path):
            shutil.rmtree(link_path)
        elif os.path.exists(link_path):
            os.remove(link_path)
        os.symlink(os.path.join("..", "sv", name), link_path)

    write_service("power", "/usr/local/bin/zackos-power --serve runit")
    write_service("acpid", "/usr/sbin/acpid -f")
    if desktop_bus:
        write_service("dbus", "/usr/local/sbin/zackos-dbus")
    if graphical_login:
        write_service("lightdm", display_command)
    # setsid -c claims stdin. Without the redirects both gettys would try to
    # claim /dev/console instead of their own tty.
    for tty, args in (("tty1", "tty1 38400 linux"), ("ttyS0", "-L ttyS0 115200 vt100")):
        write_service(f"agetty-{tty}",
                      f"setsid -c /sbin/agetty {args} </dev/{tty} >/dev/{tty} 2>&1")

    # Void's handoff lets runit bring udevd back if it dies. Stop the early
    # copy before starting the one runsv will watch.
    write_service(
        "udevd",
        'sh -c \'udevadm control --exit 2>/dev/null; exec /usr/sbin/udevd\''
    )
    # Keep dhcpcd in the foreground. If it forks, runsv thinks it died and starts another.
    write_service("dhcpcd", "/usr/local/sbin/dhcpcd -B", log=True)

    # Guess wrong here and the kernel can't start PID 1. Check where Nix
    # actually put runit and keep the old SysV init around for recovery.
    runit_bin = None
    for candidate in ("usr/local/bin/runit", "usr/local/sbin/runit"):
        full = os.path.join(TARGET, candidate)
        if os.path.exists(full) or os.path.islink(full):
            runit_bin = "/" + candidate
            break
    if not runit_bin:
        raise InstallError(
            "runit binary not found under /usr/local/bin or /usr/local/sbin "
            "on the target after install - refusing to write /sbin/init "
            "(this would panic on boot with 'no working init found')."
        )
    sbin_init = os.path.join(TARGET, "sbin/init")
    if os.path.exists(sbin_init) and not os.path.islink(sbin_init):
        shutil.copy2(sbin_init, sbin_init + ".sysvinit")
    with open(sbin_init, "w") as f:
        f.write(f"#!/bin/sh\nexec {runit_bin}\n")
    os.chmod(sbin_init, 0o755)



def configure_power(init, username=None, live=False):
    target = Path(TARGET)
    for group in ("power", "render"):
        run(["chroot", TARGET, "/usr/sbin/groupadd", "-f", "-r", group])
        if username:
            run(["chroot", TARGET, "/usr/sbin/usermod", "-aG", group, username])
    helper = target / "usr/local/bin/zackos-power"
    helper.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(Path(__file__).with_name("power") / "zackos-power", helper)
    helper.chmod(0o755)
    rules = target / "etc/acpi/events"
    rules.mkdir(parents=True, exist_ok=True)
    (rules / "zackos-power").write_text("event=^button/power.*\naction=/usr/local/bin/zackos-power poweroff\n")
    if init == "runit":
        for name in ("shutdown", "halt", "reboot", "poweroff"):
            path = target / "sbin" / name
            backup = path.with_name(name + ".sysvinit")
            if path.is_file() and not path.is_symlink() and not backup.exists():
                shutil.copy2(path, backup)
            temp = path.with_name(name + ".zackos-new")
            temp.unlink(missing_ok=True)
            temp.symlink_to("/usr/local/bin/zackos-power")
            temp.replace(path)
    elif not live:
        path = target / "etc/inittab"
        entries = [line for line in path.read_text().splitlines() if not line.startswith(("zp:", "za:"))]
        entries += ["zp:2345:respawn:/usr/local/bin/zackos-power --serve sysvinit",
                    "za:2345:respawn:/usr/sbin/acpid -f"]
        path.write_text("\n".join(entries) + "\n")


def check_package_cache():
    try:
        with urllib.request.urlopen("https://cache.nixos.org/nix-cache-info", timeout=12) as response:
            if b"StoreDir: /nix/store" not in response.read(4096):
                raise ValueError("unexpected response from the package cache")
    except (OSError, ValueError) as exc:
        raise InstallError(f"Cannot reach the Nix package cache over HTTPS ({exc})") from exc


def install_musl_desktop(choice, username):
    target = Path(TARGET)
    musl_desktop.unpack(target, choice, username)
    if choice == "plasma-wayland":
        copy_plasma_defaults()
        configure_desktop_terminal(native=True)
    else:
        configure_tiling_session(choice, native=True)
        configure_lightdm(f"zackos-{choice}", native=True)
        write_xinitrc(choice)
        write_tiling_config(choice, native=True)
    return musl_desktop.enable(target, choice, username)


def full_install(disk, wm_choice=None, init_choice=None, hostname="zackos",
                 root_password="", username=None, user_password=None, profile=None, identity=None, progress=None):
    profile = profile or InstallerProfile(desktop=wm_choice or "i3", init=init_choice or "sysvinit")
    errors = validate_profile(profile, require_implemented=True)
    if errors:
        raise InstallError("Profile is not installable yet: " + "; ".join(errors))
    INSTALL_LOCK.parent.mkdir(parents=True, exist_ok=True)
    with INSTALL_LOCK.open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise InstallError("Another ZackOS installation is running") from exc
        destination = selected_disk(disk, identity)
        bundled = bundled_desktop(profile)
        offline_profile = desktop_profile() if bundled else None
        if profile.libc == "glibc" and profile.desktop == "oxwm":
            check_oxwm()
        if profile.libc == "glibc" and not bundled and (profile.desktop != "none" or profile.init == "runit"):
            check_package_cache()
        if os.path.ismount(TARGET):
            raise InstallError("The installation target is already mounted")
        report = progress or (lambda step, message: None)
        report(0, "Checking available space")
        efi = Path("/sys/firmware/efi").is_dir()
        if efi and not all(path.is_file() for path in
                           (efi_image_builder(), EFI_ASSETS / "x86_64-efi/modinfo.sh", EFI_ASSETS / "x86_64-efi/kernel.img",
                            EFI_ASSETS / "unicode.pf2", Path("/usr/sbin/mkfs.fat"))):
            raise InstallError("The installation media is missing its UEFI tools.")
        if not efi:
            bios_grub_install()
        if profile.libc != "musl" and not Path("/usr/sbin/acpid").is_file():
            raise InstallError("The installation media is missing its ACPI power service.")
        # Scripts can call full_install without going through either installer.
        try:
            accounts.check_hostname(hostname)
            accounts.check_password(root_password, profile.libc)
            if username is not None or profile.desktop != "none":
                accounts.check_username(username, base_source())
                accounts.check_password(user_password, profile.libc)
            console = None
            if profile.libc == "musl":
                size = musl_desktop.minimum_mib(profile.desktop)
                if destination["bytes"] < (size + (ESP_MIB if efi else 0)) * 1024**2:
                    raise InstallError(f"Choose a disk with at least {size} MiB for musl plus space for the EFI partition.")
                console = musl.prepare(base_source(), username, root_password, user_password, profile.init)
                if profile.desktop != "none":
                    report(0, "Checking the musl desktop on the installation media")
                    musl_desktop.verify(profile.desktop, username)
        except ValueError as exc:
            raise InstallError(str(exc)) from exc
        if not console:
            check_capacity(destination, bundled, efi)
        report(0, "Preparing the disk")
        part = partition_disk(disk, identity, efi)
        esp = partition_path(disk, 1) if efi else None
        if esp:
            run(["/usr/sbin/mkfs.fat", "-F", "32", "-n", "ZACKEFI", esp])
        format_partition(part)
        with mounted_target(part):
            report(1, "Copying the base system")
            if console:
                console.install(Path(TARGET))
            else:
                copy_system()
            if esp:
                mountpoint = Path(TARGET, "boot/efi")
                mountpoint.mkdir(parents=True, exist_ok=True)
                run(["mount", "-t", "vfat", "-o", "umask=0077", esp, str(mountpoint)])
            write_fstab(part, esp=esp)
            write_profile(profile)
            set_hostname(hostname)
            if console:
                manager = None
                if profile.desktop != "none":
                    report(2, "Copying musl desktop packages from the installation media")
                    manager = install_musl_desktop(profile.desktop, username)
                    report(3, "Indexing fonts, applications and devices")
                    if chroot_run("/usr/local/sbin/cache-desktop").returncode:
                        raise InstallError("Could not prepare the musl desktop caches. Check the install log.")
                report(3, f"Setting up {profile.init} services")
                musl.install_init(Path(TARGET), profile.init, manager)
            else:
                set_root_password(root_password)
                if offline_profile:
                    report(2, "Copying desktop packages from the installation media")
                    populate_desktop(offline_profile)
                elif profile.desktop == "none":
                    report(2, "Setting up the console")
                else:
                    report(2, "Downloading and installing desktop packages")
                install_wm(profile.desktop, bundled)
                report(3, "Setting up accounts and services")
                if username:
                    create_user(username, user_password,
                                shell=DESKTOP_SHELL if profile.desktop != "none" else "/bin/bash")
                configure_power(profile.init, username)
                install_init(profile.init, part, bundled)
            report(4, "Installing GRUB")
            install_bootloader(disk, part, esp=esp)
            if not console and profile.desktop != "none" and username:
                marker = Path(TARGET, "boot/grub/zackos-first-user")
                marker.write_text(username + "\n")
                marker.chmod(0o600)
            report(4, "Finishing writes to the disk")
            run(["sync"])
        log("Install complete!")
