#!/usr/bin/env python3
"""Boot offline and check the installer before any disk is selected."""
import argparse
import json
from pathlib import Path
import runpy
import subprocess
import tempfile
from types import SimpleNamespace


VM = runpy.run_path(str(Path(__file__).with_name("test-vm-install.py")))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("iso", type=Path)
    parser.add_argument("--screenshot", type=Path, help="save the live user's installer screenshot as a PNG")
    parser.add_argument("--accel", choices=("tcg", "kvm"), default="tcg")
    parser.add_argument("--small-screen", action="store_true", help="Check the installer below the panel at 640x480")
    args = parser.parse_args()
    opts = SimpleNamespace(video="virtio", firmware="bios", accel=args.accel, offline=True,
                           small_screen=args.small_screen)
    with tempfile.TemporaryDirectory() as temp:
        vm = VM["Qemu"](Path(temp), opts)
        try:
            vm.boot(args.iso.resolve())
            live = VM["Serial"](vm.serial, "zackos", VM["LIVE_AUTH"], tcg=args.accel == "tcg")
            with live.sock:
                VM["check_live_desktop"](vm, live, args.screenshot or Path(temp, "installer.png"))
        finally:
            vm.close()

        # Check all guest-visible extents, including the backup GPT at the end.
        extents = subprocess.check_output(["qemu-img", "map", "--output=json", vm.disk])
        if any(extent["present"] for extent in json.loads(extents)):
            raise ValueError("The installer wrote to the disk before confirmation")
        print("Offline ISO opened the installer as live and left the disk untouched.")


if __name__ == "__main__":
    main()
