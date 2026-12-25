"""Offline BusyBox console. The live image supplies GRUB and the kernel."""
from dataclasses import dataclass, field
import os
from pathlib import Path
import re
import shutil
import subprocess
import time

PAYLOAD = Path(__file__).resolve().parents[1] / "musl"
REQUIRED = {"sh", "init", "mount", "getty", "login", "poweroff", "reboot", "udhcpc", "ip", "killall5",
            "acpid", "awk", "cat", "readlink", "mkdir", "hostname", "ifconfig", "syslogd", "klogd", "sleep", "sync"}


def password_hash(password):
    # Keep the password out of argv and out of the install log.
    result = subprocess.run(["openssl", "passwd", "-6", "-stdin"], input=password.encode() + b"\n",
                            capture_output=True, check=True, timeout=15)
    hashed = result.stdout.decode("ascii").strip()
    if not re.fullmatch(r"\$6\$[./A-Za-z0-9]{1,16}\$[./A-Za-z0-9]{86}", hashed):
        raise ValueError("Unable to prepare the console password.")
    return hashed


@dataclass(frozen=True)
class Console:
    image: Path
    modules: Path
    applets: tuple
    username: str | None
    shadow: str = field(repr=False)

    def install(self, root):
        shutil.copytree(PAYLOAD / "root", root, dirs_exist_ok=True)
        for name in ("bin", "boot", "dev", "home", "media", "mnt", "proc", "root", "run",
                     "sys", "tmp", "usr/lib", "var/log"):
            (root / name).mkdir(parents=True, exist_ok=True)
        (root / "root").chmod(0o700)
        (root / "tmp").chmod(0o1777)
        for link, target in (("sbin", "bin"), ("lib", "usr/lib"), ("usr/bin", "../bin"),
                             ("usr/sbin", "../bin"), ("var/run", "../run")):
            (root / link).symlink_to(target)
        shutil.copy2(PAYLOAD / "busybox", root / "bin/busybox")
        shutil.copy2(PAYLOAD / "libc.so", root / "usr/lib/libc.so")
        (root / "usr/lib/ld-musl-x86_64.so.1").symlink_to("libc.so")
        (root / "bin/ldd").symlink_to("../lib/libc.so")
        for applet in self.applets:
            (root / "bin" / applet).symlink_to("busybox")
        shutil.copy2(self.image, root / "boot")
        shutil.copytree(self.modules, root / "usr/lib/modules" / self.modules.name, symlinks=True)
        docs = root / "usr/share/doc/zackos-musl"
        docs.mkdir(parents=True)
        for name in ("COPYRIGHT.musl", "LICENSE.busybox"):
            shutil.copy2(PAYLOAD / name, docs)

        passwd = "root:x:0:0:root:/root:/bin/sh\n"
        groups = "root:x:0:\ntty:x:5:\n"
        if self.username:
            name = self.username
            home = root / "home" / name
            home.mkdir(mode=0o700)
            os.chown(home, 1000, 1000)
            passwd += f"{name}:x:1000:1000::/home/{name}:/bin/sh\n"
            groups += f"{name}:x:1000:\n"
        (root / "etc/passwd").write_text(passwd)
        (root / "etc/group").write_text(groups)
        shadow = root / "etc/shadow"
        shadow.touch(mode=0o600, exist_ok=False)
        shadow.write_text(self.shadow)


def prepare(base, username, root_password, user_password):
    """Check the media and prepare both accounts before touching the disk."""
    try:
        subprocess.run(["sha256sum", "-c", "--quiet", "SHA256SUMS"], cwd=PAYLOAD,
                       capture_output=True, check=True, timeout=30)
        for name in ("busybox", "libc.so", "root/etc/rcS", "root/etc/acpi/PWRF/00000080",
                     "root/usr/share/udhcpc/default.script"):
            if not os.access(PAYLOAD / name, os.X_OK):
                raise ValueError(f"The musl console cannot run {name}. Check the installation media.")
        # Execute the real pair together. The live system's loader is glibc.
        result = subprocess.run(["./libc.so", "./busybox", "--list"], cwd=PAYLOAD,
                                capture_output=True, check=True, timeout=15, text=True)
        applets = tuple(result.stdout.splitlines())
        if (result.stdout != (PAYLOAD / "applets").read_text()
                or not REQUIRED.issubset(applets) or len(applets) != len(set(applets))
                or any(not re.fullmatch(r"[a-z0-9_]+|\[\[?", item) for item in applets)
                or "busybox" in applets or "ldd" in applets):
            raise ValueError("Invalid BusyBox applet list.")
        images = list((base / "boot").glob("vmlinuz-*-lfs-12.4"))
        if len(images) != 1 or not images[0].stat().st_size:
            raise ValueError("Expected one installed Linux kernel on the media.")
        version = images[0].name.removeprefix("vmlinuz-").removesuffix("-lfs-12.4")
        modules = base / "usr/lib/modules" / version
        if not (modules / "modules.dep").is_file() or not (modules / "modules.dep").stat().st_size:
            raise ValueError("Missing kernel modules for the musl console.")
        today = int(time.time() // 86400)
        shadow = f"root:{password_hash(root_password)}:{today}:0:99999:7:::\n"
        if username:
            shadow += f"{username}:{password_hash(user_password)}:{today}:0:99999:7:::\n"
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError("Could not prepare the musl console. Check the installation media.") from exc
    return Console(images[0], modules, applets, username, shadow)
