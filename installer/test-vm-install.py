#!/usr/bin/env python3
"""Install and sign in on a disposable 24 GiB QEMU or VirtualBox disk."""
import argparse
import base64
import json
import os
from pathlib import Path
import re
import secrets
import shlex
import shutil
import socket
import subprocess
import tempfile
import threading
import time

from PIL import Image, ImageChops, ImageStat

HERE = Path(__file__).resolve().parent
PATH = "/nix/var/nix/profiles/default/bin:/usr/local/bin:/usr/local/sbin:/usr/bin:/usr/sbin:/bin:/sbin"
LIVE_AUTH = "/run/zackos-first-session/server.auth"
DISK_AUTH = "/run/lightdm/root/:0"


def call(*args, **kwargs):
    return subprocess.run([str(a) for a in args], check=True, **kwargs)


def connect(path, timeout=40):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        client = socket.socket(socket.AF_UNIX)
        try:
            client.connect(str(path))
            return client
        except (FileNotFoundError, ConnectionRefusedError):
            client.close()
            time.sleep(.2)
    raise TimeoutError(f"Missing VM socket {path}")


class Serial:
    prompt = b"ZACK_TEST>"

    def __init__(self, path, password, auth, *, tcg=False):
        self.tcg = tcg
        self.sock = connect(path)
        self.buf = b""
        self.sock.settimeout(1)
        self.login(password, auth)

    def login(self, password, auth):
        issue = self.until(b"login:", 360 if self.tcg else 200)
        # PAM prints "Last login:" too. Match the hostname so we can tell
        # when agetty is asking us to log in again.
        host = re.search(r"([\w.()-]+)$", issue)
        prompt = (host[1].encode() + b" login:") if host else b"login:"
        responses = []
        for _ in range(4):
            # agetty and PAM can flush queued input when they change tty modes.
            time.sleep(.3)
            self.send("root")
            marker, reply = self.expect((b"Password:", prompt), 45)
            responses.append(reply[-180:])
            if marker == prompt:
                continue
            time.sleep(.3)
            self.send(password)
            marker, reply = self.expect((b"# ", prompt), 45)
            responses.append(reply[-180:])
            if marker == b"# ":
                break
        else:
            raise RuntimeError("Console login did not reach the root shell: " +
                               repr(responses).replace(password, "[redacted]"))
        self.send("set +o history; set +o emacs; set +o vi; stty -echo cols 240; "
                  f"export PS1=ZACK_''TEST'>' DISPLAY=:0 XAUTHORITY={auth} PATH={PATH}; umask 077")
        self.until(self.prompt, 10)

    def until(self, marker, timeout):
        return self.expect((marker,), timeout)[1]

    def expect(self, markers, timeout):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            matches = [(self.buf.index(m), m) for m in markers if m in self.buf]
            if matches:
                _, marker = min(matches)
                head, self.buf = self.buf.split(marker, 1)
                return marker, head.decode(errors="replace").replace("\r", "").strip()
            try:
                block = self.sock.recv(16384)
                if not block:
                    raise EOFError("Serial closed: " + self.buf[-1500:].decode(errors="replace"))
                self.buf += block
            except socket.timeout:
                continue
        raise TimeoutError(f"Waiting for {markers!r}: {self.buf[-1800:]!r}")

    def send(self, command):
        self.sock.sendall(command.encode() + b"\n")

    def write_script(self, body, path):
        encoded = base64.b64encode(body.encode()).decode()
        self.send(f": > {path}")
        self.until(self.prompt, 8)
        for start in range(0, len(encoded), 800):
            self.send(f"echo {encoded[start:start+800]} | base64 -d >> {path}")
            self.until(self.prompt, 8)

    def run(self, body, timeout=40):
        self.write_script("set -e\n" + body, "/run/zack-test.sh")
        # Boot messages can land in the middle of a reply. If that happens,
        # read the saved output again without running the command twice.
        reply = "printf '\\nZS%s:%s:ZE\\n' \"$code\" \"$(base64 -w0 /run/zack-test.out)\""
        self.send("bash /run/zack-test.sh >/run/zack-test.out 2>&1; code=$?; " + reply)
        response = self.until(self.prompt, timeout)
        pattern = r"(?m)^ZS(\d+):([A-Za-z0-9+/=]*):ZE$"
        result = re.search(pattern, response)
        if not result:
            self.send(reply)
            response = self.until(self.prompt, 20)
            result = re.search(pattern, response)
        if not result:
            raise RuntimeError("Incomplete serial command response: " + response[-700:])
        out = base64.b64decode(result[2]).decode(errors="replace").strip()
        if int(result[1]):
            raise RuntimeError(f"Guest command failed ({result[1]}): {out[-2300:]}")
        return out

    def wait(self, check, timeout=90):
        # Each guest iteration also runs a probe, which can be slow under TCG.
        host_timeout = timeout * (2 if self.tcg else 1) + 12
        self.run(f"for n in $(seq 1 {timeout}); do if ( {check} ) >/dev/null 2>&1; "
                 f"then exit 0; fi; sleep 1; done; echo {shlex.quote('Timed out: ' + check)}; "
                 "ls -l /dev/dri 2>/dev/null || true; dmesg | grep -Ei 'vmwgfx|simpledrm|pitchlock|framebuffer' | tail -20; "
                 "tail -18 /var/log/Xorg.0.log 2>/dev/null || true; "
                 "tail -8 /var/log/lightdm/lightdm.log 2>/dev/null || true; exit 1", host_timeout)


class MuslSerial(Serial):
    """Use the same UART with BusyBox ash. This profile has no Bash or base64."""

    def login(self, password, account):
        self.until(b"login:", 360 if self.tcg else 200)
        self.send(account)
        self.until(b"Password:", 40)
        time.sleep(.2)
        self.send(password)
        self.until(b"# " if account == "root" else b"$ ", 45)
        self.send("stty -echo cols 240; export PS1=ZACK_''TEST'>'")
        self.until(self.prompt, 15)

    def run(self, body, timeout=40):
        self.send(f"(set -e; {body}); printf '\\nZS%s:ZE\\n' \"$?\"")
        reply = self.until(self.prompt, timeout)
        result = re.search(r"(?m)^ZS(\d+):ZE$", reply)
        if not result or result[1] != "0":
            raise RuntimeError("BusyBox check failed: " + reply[-700:])
        # The serial console also receives timestamped messages from the kernel.
        return re.sub(r"(?m)^\[\s*\d+\.\d+\] .*$", "", reply[:result.start()]).strip()


class Qemu:
    def __init__(self, work, options):
        self.work = work
        self.options = options
        self.serial = work / "serial.sock"
        self.monitor = work / "monitor.sock"
        self.disk = work / "disk.qcow2"
        self.proc = None
        self.log = (work / "qemu.log").open("w")
        call("qemu-img", "create", "-f", "qcow2", self.disk, "24G")
        if options.firmware == "uefi":
            ovmf = Path(os.environ.get("OVMF_DIR", "/usr/share/OVMF"))
            self.code = str(ovmf / "OVMF_CODE_4M.fd").replace(",", ",,")
            self.vars_template = ovmf / "OVMF_VARS_4M.fd"
            self.vars = work / "OVMF_VARS.fd"
            shutil.copyfile(self.vars_template, self.vars)

    def boot(self, iso=None, *, boot_from_disk=False):
        opt = self.options
        self.serial.unlink(missing_ok=True)
        self.monitor.unlink(missing_ok=True)
        machine = "pc" if opt.video == "virtio" and (iso or not opt.move_to_sata) else "q35"
        bus = "virtio" if machine == "pc" else "ide"
        nic = "user,model=" + ("virtio-net-pci" if machine == "pc" else "e1000")
        args = ["qemu-system-x86_64", "-machine", machine, "-accel", opt.accel, "-cpu", "max",
                "-smp", "2", "-m", str(getattr(opt, "memory", 3072)), "-vga", opt.video, "-display", "none",
                "-drive", f"file={self.disk},if={bus},format=qcow2",
                "-nic", "none" if getattr(opt, "offline", False) else nic,
                "-serial", f"unix:{self.serial},server=on,wait=on",
                "-monitor", f"unix:{self.monitor},server=on,wait=off"]
        if getattr(opt, "small_screen", False):
            args += ["-global", "virtio-vga.xres=640", "-global", "virtio-vga.yres=480"]
        if opt.firmware == "uefi":
            nvram = self.vars
            if not iso and opt.move_to_sata:
                # On Q35 the old boot order can drop us into the UEFI shell
                # before the firmware even tries the SATA disk.
                nvram = self.work / "OVMF_Q35_VARS.fd"
                if not nvram.exists():
                    shutil.copyfile(self.vars_template, nvram)
            args += ["-drive", f"if=pflash,unit=0,format=raw,readonly=on,file={self.code}",
                     "-drive", f"if=pflash,unit=1,format=raw,file={nvram}"]
        if iso:
            args += ["-cdrom", str(iso), "-boot", "order=c" if boot_from_disk else "once=d"]
        print("Starting QEMU", "live ISO" if iso and not boot_from_disk else "installed disk", flush=True)
        self.proc = subprocess.Popen(args, stdout=self.log, stderr=self.log)
        for _ in range(100):
            if self.proc.poll() is not None:
                raise RuntimeError((self.work / "qemu.log").read_text()[-1700:])
            if self.serial.exists():
                return
            time.sleep(.1)
        raise TimeoutError("QEMU did not create its serial socket: " + (self.work / "qemu.log").read_text()[-1700:])

    def hmp(self, command):
        timeout = 15 if self.options.accel == "tcg" else 3
        with connect(self.monitor, timeout) as client:
            client.settimeout(timeout)
            buf = b""
            while b"(qemu)" not in buf:
                block = client.recv(4096)
                if not block:
                    raise EOFError("QEMU monitor closed before the prompt")
                buf += block
            client.sendall(command.encode() + b"\n")
            buf = b""
            while b"(qemu)" not in buf:
                block = client.recv(4096)
                if not block:
                    break
                buf += block

    def screen(self, path):
        ppm = self.work / "screen.ppm"
        self.hmp(f"screendump {ppm}")
        with Image.open(ppm) as image:
            image.save(path)

    def acpi(self):
        self.hmp("system_powerdown")

    def off(self):
        self.proc.wait(timeout=180 if self.options.accel == "tcg" else 85)
        assert self.proc.returncode == 0, self.proc.returncode

    def close(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            self.proc.wait(timeout=10)
        self.log.close()


class VBox:
    def __init__(self, work, options):
        self.work = work
        self.options = options
        self.name = "ZackOS-" + secrets.token_hex(3)
        self.serial = work / "serial.sock"
        disk = work / "disk.vdi"
        self.vb("createvm", "--name", self.name, "--ostype", "Linux_64", "--basefolder", work, "--register")
        self.vb("modifyvm", self.name, "--memory", "3072", "--cpus", "2", "--ioapic", "on",
                "--firmware", "efi64" if options.firmware == "uefi" else "bios",
                "--graphicscontroller", options.video, "--vram", "64", "--accelerate3d", "off",
                "--nic1", "nat", "--nictype1", "82540EM", "--uart1", "0x3f8", "4",
                "--uartmode1", "server", self.serial)
        self.vb("createmedium", "disk", "--filename", disk, "--size", "24576")
        self.vb("storagectl", self.name, "--name", "SATA", "--add", "sata", "--controller", "IntelAhci")
        self.vb("storageattach", self.name, "--storagectl", "SATA", "--port", "0", "--device", "0",
                "--type", "hdd", "--medium", disk)

    def vb(self, *args, **kwargs):
        return call("VBoxManage", *args, **kwargs)

    def boot(self, iso=None):
        self.vb("storageattach", self.name, "--storagectl", "SATA", "--port", "1", "--device", "0",
                "--type", "dvddrive", "--medium", iso or "emptydrive")
        self.vb("modifyvm", self.name, "--boot1", "dvd" if iso else "disk", "--boot2", "disk" if iso else "none")
        self.vb("startvm", self.name, "--type", "headless")

    def screen(self, path):
        self.vb("controlvm", self.name, "screenshotpng", path)
        path.chmod(0o644)

    def acpi(self):
        self.vb("controlvm", self.name, "acpipowerbutton")

    def off(self):
        for _ in range(85):
            state = subprocess.run(["VBoxManage", "showvminfo", self.name, "--machinereadable"], capture_output=True, text=True)
            if state.returncode == 0 and 'VMState="poweroff"' in state.stdout:
                return
            time.sleep(1)
        raise TimeoutError("VirtualBox did not power down: " + state.stderr[-400:])

    def close(self):
        subprocess.run(["VBoxManage", "controlvm", self.name, "poweroff"], capture_output=True)
        self.vb("unregistervm", self.name, "--delete", capture_output=True)


def capture_boot(vm, path, done):
    frame = vm.work / "boot-frame.png"
    while not done.is_set():
        try:
            vm.screen(frame)
            with Image.open(frame) as source:
                img = source.convert("RGB")
                # The lime Z and the off-white letters should both be on screen.
                if (count_color(img, "#10191c") > img.width * img.height // 2
                        and count_color(img, "#d8ff62") >= 40
                        and count_color(img, "#f4f6ec") >= 16):
                    img.save(path)
                    return
        except (OSError, TimeoutError, subprocess.SubprocessError):
            pass
        done.wait(.2)


def count_color(frame, color):
    # Allow small RGB rounding differences between virtual displays.
    red, green, blue = ImageChops.difference(frame, Image.new("RGB", frame.size, color)).split()
    distance = ImageChops.lighter(ImageChops.lighter(red, green), blue)
    return sum(distance.histogram()[:3])


def capture_rendered(vm, path, minimum_pixels, timeout=45):
    # X can report a window as mapped while it's still a blank rectangle.
    sample = vm.work / "desktop-frame.png"
    deadline = time.monotonic() + timeout
    previous = None
    while True:
        vm.screen(sample)
        with Image.open(sample) as source:
            frame = source.convert("RGB")
        counts = {color: count_color(frame, color) for color in minimum_pixels}
        ready = all(counts[color] >= minimum for color, minimum in minimum_pixels.items())
        if ready and previous is not None and previous.size == frame.size:
            # A blinking cursor or a ticking clock shouldn't cost us the screenshot.
            changes = ImageChops.difference(previous, frame).convert("L").histogram()
            if sum(changes[8:]) <= frame.width * frame.height // 500:
                shutil.copyfile(sample, path)
                return
        previous = frame if ready else None
        if time.monotonic() >= deadline:
            failure = path.with_name(f"{path.stem}-timeout.png")
            shutil.copyfile(sample, failure)
            raise TimeoutError(f"{path.name} did not render and settle, pixels {counts}, "
                               f"expected {minimum_pixels}. Last frame saved as {failure}")
        time.sleep(.25)


def capture_plasma_desktop(vm, output):
    # Require the plain desktop and a panel at both ends of the bottom edge.
    start = time.monotonic()
    until = start + (480 if vm.options.accel == "tcg" else 45)
    next_input = start + 90
    ready = False
    while (now := time.monotonic()) < until:
        # A first login under TCG can take longer than the screen lock timer.
        if vm.options.accel == "tcg" and now > next_input:
            vm.hmp("sendkey shift 50")
            next_input = now + 90
        vm.screen(output)
        with Image.open(output) as source:
            frame = source.convert("RGB")
        w, h = frame.size
        area = (w//10, h//4, 9*w//10, 3*h//4)
        difference = ImageChops.difference(frame, Image.new("RGB", frame.size, "#303438"))
        ends = [(0, h-25, w//6, h-3), (5*w//6, h-25, w, h-3)]
        visible = (max(ImageStat.Stat(difference.crop(area)).mean) < 4 and
                   all(max(ImageStat.Stat(difference.crop(edge)).mean) > 7 for edge in ends))
        if ready and visible:
            return frame
        ready = visible
        time.sleep(1.5 if vm.options.accel == "tcg" else .6)
    raise RuntimeError("The charcoal desktop and bottom panel did not appear together")


def capture_plasma_launcher(vm, desktop, output):
    # A change in the clock can look like the menu opening. Sample just
    # the area above the launcher button.
    w, h = desktop.size
    region = (0, max(h // 3, h - 500), min(w // 2, 620), h - 38)
    until = time.monotonic() + (120 if vm.options.accel == "tcg" else 15)
    previous = None
    while time.monotonic() < until:
        time.sleep(.6)
        vm.screen(output)
        with Image.open(output) as source:
            image = source.convert("RGB")
        if image.size != desktop.size:
            previous = None
            continue
        diff = ImageChops.difference(desktop, image).crop(region)
        if max(ImageStat.Stat(diff).mean) <= 9:
            previous = None
            continue
        if previous is not None:
            changes = ImageChops.difference(previous, diff).convert("L").histogram()
            if sum(changes[8:]) <= diff.width * diff.height // 500:
                return
        previous = diff
    raise RuntimeError("The application launcher did not appear")


def check_live_desktop(vm, live, screenshot):
    if getattr(vm.options, "offline", False):
        check_no_nic(live)
    live.wait("pgrep -xu live i3 && "
              "xdotool search --onlyvisible --name '^ZackOS Panel$' getwindowgeometry --shell | grep -qx HEIGHT=30 && "
              "win=$(xdotool search --onlyvisible --name '^Install ZackOS$' | head -1) && "
              'test -n "$win" && '
              'test "$(ps -o uid= -p "$(xdotool getwindowpid "$win")" | xargs)" = "$(id -u live)"',
              timeout=180 if live.tcg else 90)
    # Wait for the light page, both action labels and the panel.
    capture_rendered(vm, screenshot, {"#303438": 15000, "#202428": 4000, "#f3f4f5": 50000, "#253848": 100})
    screen = tuple(map(int, live.run("xdotool getdisplaygeometry").split()))
    if getattr(vm.options, "small_screen", False):
        assert screen == (640, 480), screen
    geometry = live.run("xdotool search --onlyvisible --name '^Install ZackOS$' getwindowgeometry --shell")
    box = dict(line.split("=", 1) for line in geometry.splitlines())
    x, y, width, height = (int(box[key]) for key in ("X", "Y", "WIDTH", "HEIGHT"))
    assert x >= 0 and y >= 30 and x + width <= screen[0] and y + height <= screen[1], (box, screen)


def check_no_nic(guest):
    # Loopback and software-only interfaces do not have a device link.
    guest.run('for device in /sys/class/net/*/device; do test ! -e "$device"; done')


def check_boot(disk, opt):
    # Follow the symlinks into /nix/store before comparing executables.
    executable = '"$(command -v runit)"' if opt.init == "runit" else "/sbin/init"
    disk.run(f"test /proc/1/exe -ef {executable}")
    if opt.offline:
        check_no_nic(disk)
    else:
        disk.wait("ip -4 route show default | grep -q '^default'")
    disk.wait("test -S /run/zackos-power/control && pgrep -x acpid")


def check_console_terminals(disk):
    print(disk.run("test \"$(ps -p $$ -o tty= | xargs)\" = ttyS0; "
                   "ps -C agetty -o tty=,args= | grep -E '^[[:space:]]*tty1[[:space:]].*agetty .*tty1'"))


def install_as_live(live, desktop, init, root_pass, user_pass, install_timeout=None, *, libc="glibc"):
    if install_timeout is None:
        install_timeout = 5400 if live.tcg else 900
    # Leave time for startup, disk discovery and the final status reply.
    host_timeout = install_timeout + (120 if live.tcg else 50)
    live.write_script((HERE / "tests/install-as-live.py").read_text(), "/tmp/zack-test-install.py")
    live.run("chmod 644 /tmp/zack-test-install.py")
    options = json.dumps(dict(desktop=desktop, init=init, libc=libc, root_password=root_pass, user_password=user_pass))
    command = f"/usr/bin/python3 /tmp/zack-test-install.py --install-timeout {install_timeout}"
    print(live.run(f"echo {shlex.quote(options)} | su -s /bin/sh -c {shlex.quote(command)} live", host_timeout), flush=True)


def password_check(disk, command, password, *, success=True):
    # Keep the shell around to collect the exit status. If it execs su,
    # su becomes the session leader and can hang up the tty after login.
    tty_command = command + '; result=$?; exit "$result"'
    user_command = "test \"$(id -u)\" -ne 0 && exec script -qe -c " + shlex.quote(tty_command) + " /dev/null"
    disk.send("su -s /bin/sh -c " + shlex.quote(user_command) + " tester; printf '\\nZAUTH=%s\\n' \"$?\"")
    prompt, _ = disk.expect((b"assword:", disk.prompt), 20)
    if prompt == disk.prompt:
        raise RuntimeError("The command did not ask the regular user to authenticate")
    disk.send(password)
    result = disk.until(disk.prompt, 25)
    if success:
        # acpid can write to the console between id's output and the exit status.
        if not re.search(r"(?ms)^0\n.*?^ZAUTH=0$", result):
            detail = result.replace(password, "[redacted]")[-400:]
            raise RuntimeError(f"Authenticated command did not report root UID 0: {detail!r}")
    elif "Authentication failure" not in result or not re.search(r"(?m)^ZAUTH=[1-9]\d*$", result):
        raise RuntimeError("Unexpected result from the original release's su")


def check_system_tools(disk, root_pass, user_pass, *, online=False):
    disk.run("test \"$(stat -c '%u:%g:%a' /usr/bin/su)\" = 0:0:4755; "
             "test \"$(stat -c '%u:%g:%a' /usr/bin/passwd)\" = 0:0:4755; "
             "test \"$(stat -c '%u:%g:%a' /usr/bin/sudo)\" = 0:0:4755; "
             "test \"$(stat -c '%u:%g:%a' /etc/shadow)\" = 0:0:600; visudo -c; "
             "id -nG tester | tr ' ' '\\n' | grep -qx wheel; "
             "if su -s /bin/sh -c 'sudo -kn /usr/bin/id -u' tester; then exit 1; fi; "
             "if sudo -l -U nobody /usr/bin/id -u >/dev/null 2>&1; then exit 1; fi")
    password_check(disk, "su - root -c '/usr/bin/id -u'", root_pass)
    password_check(disk, "sudo -k -p 'Password:' /usr/bin/id -u", user_pass)
    disk.write_script((HERE / "tests/download-tools.py").read_text(), "/tmp/zack-download-tools.py")
    disk.run("chmod 644 /tmp/zack-download-tools.py")
    command = "/usr/bin/python3 /tmp/zack-download-tools.py" + (" --https" if online else "")
    print(disk.run("su -s /bin/sh -c " + shlex.quote(command) + " tester", 100), flush=True)
    print("Verified separate su and sudo passwords from the regular account.", flush=True)


def check_musl_desktop(vm, disk, opt, password):
    plasma = opt.desktop == "plasma-wayland"
    disk.run("sudo -u tester sh -c 'test ! -r /etc/shadow && touch /home/tester/check'; visudo -c")
    disk.send("sudo -u tester sudo -k -p 'Password:' /usr/bin/id -u")
    disk.until(b"Password:", 45)
    disk.send(password)
    assert disk.until(disk.prompt, 60).splitlines()[-1] == "0"
    if plasma:
        disk.wait("pgrep -u sddm -f '^/usr/bin/sddm-greeter' && ls /run/sddm/xauth_*")
        auth = "$(ls /run/sddm/xauth_* | head -1)"
    else:
        disk.wait("grep -q 'Prompt greeter with' /var/log/lightdm/lightdm.log", 170)
        auth = "/run/lightdm/root/:0"
    disk.send(f"export DISPLAY=:0 XAUTHORITY={auth}")
    disk.until(disk.prompt, 10)
    capture_rendered(vm, opt.output / "login.png", {"#303438": 50000}, timeout=200)
    disk.run(f"xdotool type --clearmodifiers --delay 100 {password}; xdotool key Return")
    if plasma:
        disk.wait("pgrep -xu tester plasmashell && pgrep -xu tester kwin_wayland", 600)
        desktop = capture_plasma_desktop(vm, opt.output / "plasma-desktop.png")
        disk.run("grep -qx menuLabel=Applications /home/tester/.config/plasma-org.kde.plasma.desktop-appletsrc")
        if opt.platform == "qemu":
            vm.hmp("sendkey meta_l 50")
            capture_plasma_launcher(vm, desktop, opt.output / "plasma-launcher.png")
            vm.hmp("sendkey ret 50")
            disk.wait("pgrep -xu tester dolphin", 150)
        binary = "/usr/bin/plasmashell"
    else:
        disk.wait(f"pgrep -xu tester {opt.desktop}", 150)
        binary = "/usr/bin/i3" if opt.desktop == "i3" else "/usr/local/bin/oxwm"
        if opt.desktop == "i3":
            disk.wait("xdotool search --onlyvisible --name '^ZackOS Panel$'", 150)
        else:
            # OxWM starts before it has read its key bindings and drawn the bar.
            capture_rendered(vm, opt.output / "oxwm.png", {"#303438": 50000, "#202428": 6000}, timeout=150)
        disk.run("xdotool key --delay 100 Super_L+d")
        disk.wait("xdotool search --onlyvisible --name '^ZackOS Applications$'", 180)
        capture_rendered(vm, opt.output / "launcher.png", {"#405569": 4500, "#191c1f": 2500}, timeout=100)
        disk.run("xdotool key Escape")
        disk.wait("! xdotool search --onlyvisible --name '^ZackOS Applications$'")
        disk.run("xdotool key --delay 100 Super_L+Return")
        disk.wait("xdotool search --onlyvisible --class kitty && pgrep -xu tester zsh", 280)
    disk.run(f"ldd {binary} | grep ld-musl; test ! -e /nix; test -S /run/zackos-power/control")
    vm.screen(opt.output / "desktop.png")
    print("Verified native musl desktop and user login", opt.desktop, flush=True)


def check_musl_init(disk, opt):
    executable = "/usr/local/bin/runit" if opt.init == "runit" else "/bin/busybox"
    disk.run(f'test "$(readlink /proc/1/exe)" = {executable}; '
             f'grep -Fx \'init = "{opt.init}"\' /etc/zackos/profile.toml')
    if opt.init == "runit":
        services = ["acpid", "tty1", "tty2", "ttyS0"]
        if opt.desktop != "none":
            services.extend(["power", "sddm" if opt.desktop == "plasma-wayland" else "lightdm"])
        for service in services:
            disk.wait(f"sv status {service} | grep -q '^run:'")
    print("Verified PID 1 and installed init", opt.init, flush=True)


def check_musl(vm, opt, root_pass, user_pass, kernel, firmware, tcg):
    graphical = opt.desktop != "none"
    disk = (MuslSerial(vm.serial, root_pass, "root", tcg=tcg) if graphical else
            MuslSerial(vm.serial, user_pass, "tester", tcg=tcg))
    # ash reads a byte at a time. Some /proc/sys files return EOF on the second read.
    levels = disk.run("cat /proc/sys/kernel/printk").split()
    assert levels and levels[0] == "4", levels
    if graphical:
        check_musl_desktop(vm, disk, opt, user_pass)
    else:
        disk.run('test "$(id -u)" = 1000; test "$HOME" = /home/tester; test ! -r /etc/shadow; touch ~/check')
        vm.screen(opt.output / "console.png")
        disk.send("exit")
        disk.login(root_pass, "root")
    disk.run(firmware)
    check_musl_init(disk, opt)
    print(disk.run('test "$(id -u)" = 0; '
                   'test ! -e /lib64/ld-linux-x86-64.so.2; test -s /usr/lib/modules/$(uname -r)/modules.dep; '
                   'grep -Fx \'libc = "musl"\' /etc/zackos/profile.toml; uname -r; ldd /bin/sh | grep ld-musl'), flush=True)
    # Console messages can interrupt even a single line of sha256sum output.
    # Let the guest compare the bytes and send us the exit status.
    disk.run(f"printf '{kernel}  %s\\n' /boot/vmlinuz-* | sha256sum -c -")
    print("Matching live and installed kernel SHA-256", kernel, flush=True)
    if not opt.offline:
        disk.run("for i in $(seq 1 30); do ip route | grep '^default' && exit 0; sleep 1; done; exit 1", 90)
    boot_id = disk.run("cat /proc/sys/kernel/random/boot_id")
    disk.send("reboot")
    disk.until(b"Linux version ", 360 if tcg else 180)
    disk.login(root_pass, "root")
    assert disk.run("cat /proc/sys/kernel/random/boot_id") != boot_id
    check_musl_init(disk, opt)
    disk.run("test -f /home/tester/check; test -w /etc; pidof acpid")
    if opt.shutdown == "acpi":
        vm.acpi()
    elif graphical:
        disk.wait("test -S /run/zackos-power/control")
        disk.send("sudo -u tester /usr/local/bin/zackos-power poweroff")
    else:
        disk.send("poweroff")
    vm.off()
    disk.sock.close()
    print("Verified musl user and root login, reboot, persistent home and poweroff.", flush=True)


def check_vm(vm, opt):
    root_pass, user_pass = secrets.token_hex(12), secrets.token_hex(10)
    tcg = opt.platform == "qemu" and opt.accel == "tcg"
    start = time.monotonic()
    vm.boot(opt.iso)
    live = Serial(vm.serial, "zackos", LIVE_AUTH, tcg=tcg)
    firmware = "test -d /sys/firmware/efi" if opt.firmware == "uefi" else "test ! -d /sys/firmware/efi"
    live.run(firmware)
    check_live_desktop(vm, live, opt.output / "live-installer.png")
    print(f"Live i3 and installer visible in {time.monotonic()-start:.1f}s.", flush=True)
    print(live.run("ls -l /dev/dri; xdotool getdisplaygeometry; compgen -G '/dev/dri/card[0-9]*'; "
                   "grep -m1 'Using input driver.*libinput' /var/log/Xorg.0.log; "
                   "for f in /mnt/zackos-base/{build.log,build_ch8.log,ch5_output.log,ch6_output.log,ch8_output.log,cmake_build.log}; do test ! -e \"$f\"; done"))
    kernel = live.run("cmp /mnt/cdrom/boot/vmlinuz /mnt/zackos-base/boot/vmlinuz-*; "
                      "sha256sum /mnt/cdrom/boot/vmlinuz | cut -d' ' -f1")
    assert re.fullmatch(r"[0-9a-f]{64}", kernel)
    print("Live kernel", live.run("uname -r"), flush=True)
    install_as_live(live, opt.desktop, opt.init, root_pass, user_pass, opt.install_timeout, libc=opt.libc)
    print("Shutting down the live session with the virtual ACPI button.", flush=True)
    vm.acpi()
    vm.off()
    live.sock.close()

    vm.boot()
    if opt.libc == "musl":
        return check_musl(vm, opt, root_pass, user_pass, kernel, firmware, tcg)
    done = threading.Event()
    grab = None
    if opt.video == "virtio" and opt.accel == "kvm":
        grab = threading.Thread(target=capture_boot, args=(vm, opt.output / "boot-splash.png", done), daemon=True)
        grab.start()
    try:
        disk = Serial(vm.serial, root_pass, DISK_AUTH, tcg=tcg)
    finally:
        done.set()
        if grab:
            grab.join(5)
    disk.run(firmware)
    check_boot(disk, opt)
    check_system_tools(disk, root_pass, user_pass)
    digest = disk.run("sha256sum /boot/vmlinuz-* | cut -d' ' -f1")
    assert digest == kernel, (digest, kernel)
    print("Matching live and installed kernel SHA-256", digest, flush=True)
    if opt.move_to_sata:
        root = "/dev/sda2" if opt.firmware == "uefi" else "/dev/sda1"
        assert disk.run("findmnt -no SOURCE /") == root
    print(disk.run("findmnt /; uname -r; id tester; if [ -d /sys/firmware/efi ]; then "
                   "test -s /boot/efi/EFI/BOOT/BOOTX64.EFI; findmnt /boot/efi; fi"))
    disk.wait("grep -q 'Prompt greeter with' /var/log/lightdm/lightdm.log && "
              "xdotool search --onlyvisible --class lightdm-gtk-greeter")
    # Charcoal desktop, greeter form, and focused password field.
    capture_rendered(vm, opt.output / "login.png", {"#303438": 50000, "#383e44": 6500, "#d8ff62": 400})
    state = "/var/lib/lightdm/.cache/lightdm-gtk-greeter/state"
    disk.run(f"if ! grep -qx last-user=tester {state}; then n=$(wc -l </etc/passwd); xdotool key --repeat $n Up; "
             f"for i in $(seq 1 $n); do grep -qx last-user=tester {state} && break; xdotool key Down; sleep .2; done; fi; "
             f"grep -qx last-user=tester {state}; xdotool type --clearmodifiers {user_pass}; xdotool key Return")
    if opt.desktop == "oxwm":
        disk.wait("pgrep -xu tester oxwm")
        disk.run("if pgrep -xu tester i3; then exit 1; fi; "
                 "grep -qx 'user-session=zackos-oxwm' /etc/lightdm/lightdm.conf; "
                 "grep -qx 'desktop = \"oxwm\"' /etc/zackos/profile.toml; "
                 "cmp /etc/skel/.config/oxwm/config.lua /home/tester/.config/oxwm/config.lua; "
                 "test -s /usr/local/share/applications/oxwm-manual.desktop; "
                 "su -s /bin/sh -c 'man -w oxwm && /usr/local/bin/oxwm --validate' tester")
    else:
        disk.wait("pgrep -xu tester i3 && xdotool search --onlyvisible --name '^ZackOS Panel$'")
        disk.run("xdotool search --onlyvisible --name '^ZackOS Panel$' getwindowgeometry --shell | grep -qx HEIGHT=30")
    capture_rendered(vm, opt.output / "desktop.png", {"#303438": 100000, "#202428": 6000, "#d8ff62": 45},
                     timeout=100 if tcg else 45)
    disk.run("xdotool key Super_L+d")
    disk.wait("xdotool search --onlyvisible --name '^ZackOS Applications$'")
    capture_rendered(vm, opt.output / "launcher.png", {"#405569": 4500, "#191c1f": 2500})
    disk.run("xdotool key Escape; xdotool key Super_L+Return")
    disk.wait("xdotool search --onlyvisible --class kitty && pgrep -xu tester zsh")
    # Under TCG, Zsh can be ready long before Kitty draws the prompt.
    timeout = 180 if tcg else 45
    capture_rendered(vm, opt.output / "kitty.png", {"#1b1e21": 65000, "#92bbd9": 20, "#c5d2a1": 30},
                     timeout=timeout)
    with Image.open(opt.output / "kitty.png") as frame:
        assert count_color(frame.convert("RGB"), "#c5d2a1") < 500, "Unexpected startup logo"
    disk.run("xdotool type --delay 75 fastfetch; xdotool key Return")
    capture_rendered(vm, opt.output / "fastfetch.png", {"#c5d2a1": 900, "#92bbd9": 250}, timeout=timeout)
    if opt.desktop == "oxwm":
        disk.run("xdotool key Super_L+2")
        capture_rendered(vm, opt.output / "tag2.png", {"#303438": 100000, "#d8ff62": 45})
        disk.run("xdotool key Super_L+1; xdotool key Super_L+F2")
        disk.wait("xdotool search --onlyvisible --class '[Tt]hunar'")
        # Open / so we can wait for the folder icons. A fresh home can be empty.
        disk.wait("xdotool getactivewindow getwindowname | grep -i Thunar")
        disk.run("xdotool key ctrl+l; xdotool type /; xdotool key Return")
        disk.wait("xdotool getactivewindow getwindowname | grep -E '^(/|File System)'")
        capture_rendered(vm, opt.output / "tiles.png",
                         {"#1b1e21": 50000, "#8297a9": 400, "#a4caee": 4500}, timeout=timeout)
    print(f"Signed in to {opt.desktop}, checked the bar and menu, and ran Fastfetch in Kitty.", flush=True)
    if opt.init == "runit":
        check_console_terminals(disk)
        print(disk.run("shutdown -c; shutdown -r +5; zackos-power status | grep reboot; "
                       "shutdown -c; zackos-power status | grep none; "
                       "if shutdown -x; then exit 1; fi; if su -s /bin/sh -c '/sbin/shutdown -h +1' tester; then exit 1; fi"))
    disk.run("if su -s /bin/sh -c '/usr/local/bin/zackos-power poweroff' nobody; then exit 1; fi; "
             "su -s /bin/sh -c '/usr/local/bin/zackos-power status' tester")
    reboots = 2 if opt.platform == "virtualbox" and opt.firmware == "uefi" else 1
    for _ in range(reboots):
        boot_id = disk.run("cat /proc/sys/kernel/random/boot_id")
        disk.send("su -s /bin/sh -c '/usr/local/bin/zackos-power reboot' tester")
        # Ignore getty output from the old system while init stops its services.
        disk.expect((b"GNU GRUB", b"Start ZackOS", b"Linux version 6.",
                     b"enter stage: /etc/runit/1", b"INIT: version"), 360 if tcg else 180)
        disk.login(root_pass, DISK_AUTH)
        assert disk.run("cat /proc/sys/kernel/random/boot_id") != boot_id, "The VM did not restart"
        check_boot(disk, opt)
        if opt.init == "runit":
            check_console_terminals(disk)
    if opt.shutdown == "acpi":
        vm.acpi()
    else:
        disk.send("su -s /bin/sh -c '/usr/local/bin/zackos-power poweroff' tester")
    vm.off()
    disk.sock.close()
    print(f"Verified user reboot and installed {opt.shutdown} poweroff.", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("iso", type=lambda s: Path(s).resolve())
    parser.add_argument("platform", choices=("qemu", "virtualbox"))
    parser.add_argument("video", choices=("virtio", "std", "vmware", "vmsvga", "vboxsvga"))
    parser.add_argument("firmware", choices=("bios", "uefi"))
    parser.add_argument("--libc", choices=("glibc", "musl"), default="glibc")
    parser.add_argument("--desktop", choices=("i3", "oxwm", "plasma-wayland", "none"))
    parser.add_argument("--init", choices=("runit", "sysvinit", "busybox"))
    parser.add_argument("--accel", choices=("kvm", "tcg"), default="kvm")
    parser.add_argument("--offline", action="store_true",
                        help="Remove the QEMU network adapter for installation, first boot and reboot")
    parser.add_argument("--install-timeout", type=int, metavar="SECONDS",
                        help="Guest installation timeout (default: 5400 with QEMU TCG, 900 otherwise)")
    parser.add_argument("--shutdown", choices=("user", "acpi"), default="user")
    parser.add_argument("--move-to-sata", action="store_true", help="Install on VirtIO, then boot the disk on SATA")
    parser.add_argument("--output", type=Path, required=True)
    opt = parser.parse_args()
    if opt.libc == "musl":
        if opt.init == "sysvinit":
            parser.error("--libc musl supports --init busybox or runit.")
        opt.desktop, opt.init = opt.desktop or "none", opt.init or "busybox"
    else:
        if opt.init == "busybox":
            parser.error("--init busybox requires --libc musl.")
        if opt.desktop in ("none", "plasma-wayland"):
            parser.error("This desktop test requires --libc musl.")
        opt.desktop, opt.init = opt.desktop or "i3", opt.init or "runit"
    if opt.install_timeout is not None and opt.install_timeout <= 0:
        parser.error("--install-timeout must be a positive integer")
    if opt.offline and opt.platform != "qemu":
        parser.error("--offline requires QEMU")
    opt.output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="zackvm-") as folder:
        vm = (Qemu if opt.platform == "qemu" else VBox)(Path(folder), opt)
        try:
            check_vm(vm, opt)
        finally:
            vm.close()


if __name__ == "__main__":
    main()
