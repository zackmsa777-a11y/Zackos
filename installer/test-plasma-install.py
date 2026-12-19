"""Install the online Plasma profile and capture its first ordinary-user session."""
import argparse
from pathlib import Path
import runpy
import secrets
import tempfile
import time
from types import SimpleNamespace

from PIL import Image, ImageChops, ImageStat

HERE = Path(__file__).resolve().parent
VM = runpy.run_path(str(HERE / "test-vm-install.py"))
PROBE = "python3 /tmp/zackos-check-plasma.py "


def key(vm, name):
    vm.hmp("sendkey " + name + " 35")
    time.sleep(.09)


def sign_in(vm, disk, password):
    state = "/var/lib/lightdm/.cache/lightdm-gtk-greeter/state"
    disk.wait("pgrep -f '[l]ightdm-gtk-greeter' && grep -q 'Prompt greeter with' /var/log/lightdm/lightdm.log")
    selected = "grep -qx last-user=tester " + state
    if disk.run("if " + selected + "; then echo yes; fi") != "yes":
        count = int(disk.run("wc -l </etc/passwd"))
        for _ in range(count):
            key(vm, "up")
        for _ in range(count):
            if disk.run("if " + selected + "; then echo yes; fi") == "yes":
                break
            key(vm, "down")
    disk.run(selected)
    for character in password:
        key(vm, character)
    key(vm, "ret")
    disk.wait("pgrep -u tester -f '/[.]?kwin_x11(-wrapped)?( |$)' && pgrep -u tester -f '/[.]?plasmashell(-wrapped)?( |$)'", 100)


def capture_wallpaper(vm, output):
    # Require the plain desktop and a panel at both ends of the bottom edge.
    until = time.monotonic() + (480 if vm.options.accel == "tcg" else 45)
    ready = False
    while time.monotonic() < until:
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


def capture_launcher(vm, desktop, output):
    # The menu opens above the left end of the bottom panel. Keep the
    # taskbar, its clock, and the empty top of the desktop out of the sample.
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


def check(vm, iso, init, out, install_timeout=None):
    root_pass, user_pass = secrets.token_hex(12), secrets.token_hex(10)
    tcg = vm.options.accel == "tcg"
    vm.boot(iso)
    live = VM["Serial"](vm.serial, "zackos", VM["LIVE_AUTH"], tcg=tcg)
    VM["check_live_desktop"](vm, live, out / "live-installer.png")
    live.wait("getent hosts cache.nixos.org")
    try:
        # The online Plasma profile also downloads and unpacks the KDE packages.
        if install_timeout is None and tcg:
            install_timeout = 7200
        VM["install_as_live"](live, "plasma-x11", init, root_pass, user_pass, install_timeout)
    except Exception:
        vm.screen(out / "installer-display.png")
        print(live.run("free -m; df -h /mnt/target 2>/dev/null || :; "
                       "dmesg | grep -Ei 'out of memory|oom-kill|killed process|I/O error' | tail -16 || :"), flush=True)
        raise
    vm.acpi()
    vm.off()
    live.sock.close()

    vm.boot()
    disk = VM["Serial"](vm.serial, root_pass, VM["DISK_AUTH"], tcg=tcg)
    try:
        pid1 = disk.run("readlink /proc/1/exe")
        assert Path(pid1).name == {"runit": "runit", "sysvinit": "init"}[init], pid1
        print("PID 1:", pid1, flush=True)
        VM["check_system_tools"](disk, root_pass, user_pass)
        print(disk.run("cat /etc/zackos/profile.toml; grep -qx user-session=zackos-plasma /etc/lightdm/lightdm.conf; "
                       "getent passwd tester | grep -q ':/nix/var/nix/profiles/default/bin/zsh$'; "
                       "test -s /home/tester/.config/kitty/kitty.conf; test -s /home/tester/.config/fastfetch/config.jsonc"), flush=True)
        disk.write_script((HERE / "tests/plasma-session.py").read_text(), "/tmp/zackos-check-plasma.py")
        sign_in(vm, disk, user_pass)
        disk.run("test \"$(stat -c '%u:%a' /tmp/.ICE-unix)\" = 0:1777")
        # A running shell can still be busy loading its first QML scene.
        # Let the panel render before making synchronous D-Bus queries.
        disk.wait("! pgrep -u tester -f '/[.]?ksplashqml(-wrapped)?( |$)'", 300 if tcg else 100)
        desktop = capture_wallpaper(vm, out / "plasma-desktop.png")
        disk.wait(PROBE + "layout", 70)
        print(disk.run(PROBE + "layout"), flush=True)

        disk.run(PROBE + "launcher")
        capture_launcher(vm, desktop, out / "plasma-launcher.png")
        key(vm, "esc")
        disk.run(PROBE + "konsole")
        disk.wait("pgrep -xu tester zsh && ls /home/tester/.cache/zsh/zcompdump-* >/dev/null "
                  "&& ! pgrep -u tester -x fastfetch", 180 if tcg else 90)
        # Wait for Konsole to draw the prompt before sending keystrokes.
        VM["capture_rendered"](vm, out / "plasma-prompt.png", {"#1b1e21": 65000, "#92bbd9": 20},
                               timeout=180 if tcg else 45)
        for character in "ps -p 1 -o comm= | tee pid1":
            key(vm, {" ": "spc", "-": "minus", "=": "equal", "|": "shift-backslash"}.get(character, character))
        key(vm, "ret")
        expected = "runit" if init == "runit" else "init"
        disk.wait(f"grep -qx {expected} /home/tester/pid1", 60 if tcg else 20)
        time.sleep(1.5 if tcg else .4)
        vm.screen(out / "plasma-konsole.png")
        vm.acpi()
        vm.off()
    except Exception:
        vm.screen(out / "last-display.png")
        print(disk.run("tail -30 /var/log/lightdm/lightdm.log || :; "
                       "tail -30 /home/tester/.xsession-errors 2>/dev/null || :; "
                       "cat /home/tester/.config/kdedefaults/package 2>/dev/null || :; "
                       + PROBE + "layout 2>&1 || :"), flush=True)
        raise
    finally:
        disk.sock.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("iso", type=Path)
    parser.add_argument("init", choices=("runit", "sysvinit"))
    parser.add_argument("--accel", choices=("kvm", "tcg"), default="kvm")
    parser.add_argument("--memory-mib", type=int, default=4096)
    parser.add_argument("--install-timeout", type=int, metavar="SECONDS",
                        help="Guest installation timeout (default: 7200 with QEMU TCG, 900 otherwise)")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.install_timeout is not None and args.install_timeout <= 0:
        parser.error("--install-timeout must be a positive integer")
    args.output.mkdir(parents=True, exist_ok=True)
    options = SimpleNamespace(video="virtio", firmware="bios", accel=args.accel, move_to_sata=False, memory=args.memory_mib)
    with tempfile.TemporaryDirectory(prefix="zackos-plasma-") as directory:
        vm = VM["Qemu"](Path(directory), options)
        try:
            check(vm, args.iso.resolve(), args.init, args.output, args.install_timeout)
        finally:
            vm.close()


if __name__ == "__main__":
    main()
