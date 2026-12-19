"""Switch a stock ZackOS v5.12 i3 account to Classic without reinstalling."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

DESKTOP = Path(__file__).resolve().parent / "desktop"
PANEL = Path("/nix/var/nix/profiles/default/bin/zackos-panel")
SKEL = Path("/etc/skel")
STATE = ".config/zackos-classic"
FILES = {
    ".config/i3/config": "i3.conf",
    ".config/kitty/kitty.conf": "kitty.conf",
    ".zshrc": "zshrc",
}
SYSTEM_MAIN = "/usr/local/lib/zackos-installer/desktop/panel/main.py"


def safe_parent(home, path):
    if path.parent.resolve() != path.parent or path.is_symlink() or not path.is_relative_to(home):
        raise ValueError(f"Keep your existing setup. Found a redirected path at {path}.")


def check(home):
    state = home / STATE
    safe_parent(home, state)
    if state.exists():
        raise ValueError(f"{state} already exists. Use restore to switch back.")
    if "exec_always --no-startup-id zackos-panel\n" not in (SKEL / ".config/i3/config").read_text():
        raise ValueError("This switch is for the stock ZackOS v5.12 i3 desktop.")
    for name in FILES:
        path = home / name
        safe_parent(home, path)
        if not path.is_file() or path.read_bytes() != (SKEL / name).read_bytes():
            raise ValueError(f"{path} differs from the system defaults. Keeping your settings.")
    wrapper = PANEL.read_text()
    if wrapper.count(SYSTEM_MAIN) != 1:
        raise ValueError("Unrecognized ZackOS panel launcher. Keeping your settings.")
    return wrapper.replace(SYSTEM_MAIN, f'"$HOME/{STATE}/panel/main.py"')


def stage(home, directory, wrapper):
    # The installed wrapper already knows how to start GTK and talk to the running panel.
    (directory / "panel").mkdir()
    for name in ("main.py", "launcher.py", "panelbar.py", "panel.css", "volume.conf"):
        shutil.copyfile(DESKTOP / "panel" / name, directory / "panel" / name)
    command = directory / "zackos-panel"
    command.write_text(wrapper)
    command.chmod(0o700)
    for name in ("kitty.conf", "zshrc"):
        shutil.copyfile(DESKTOP / "terminal" / name, directory / name)
    shutil.copyfile(DESKTOP / "orbit.png", directory / "orbit.png")
    config = (DESKTOP / "i3.conf").read_text()
    config = config.replace("zackos-panel", f"~/{STATE}/zackos-panel")
    config = config.replace("/usr/share/backgrounds/zackos", f"~/{STATE}")
    if not os.path.lexists(home / ".Xresources"):
        shutil.copyfile(DESKTOP / "Xresources", directory / "Xresources")
        config += f"\nexec_always --no-startup-id xrdb -nocpp -merge ~/{STATE}/Xresources\n"
    (directory / "i3.conf").write_text(config)
    subprocess.run(["i3", "-C", "-c", directory / "i3.conf"], check=True)
    # Back up every file before changing any of them. Keep the original permissions.
    for name, target in FILES.items():
        os.link(home / name, directory / (target + ".original"), follow_symlinks=False)
        (directory / (target + ".link")).symlink_to(home / STATE / target)


def restore(home):
    state = home / STATE
    safe_parent(home, state)
    pending = []
    for name, target in FILES.items():
        path = home / name
        original = state / (target + ".original")
        safe_parent(home, original)
        if path.parent.resolve() != path.parent:
            raise ValueError(f"Redirected directory at {path.parent}. Keeping your settings.")
        if path.is_symlink() and path.readlink() == state / target:
            if not original.is_file():
                raise ValueError(f"Missing backup at {original}. Keeping your settings.")
            pending.append((original, path))
        elif not (original.is_file() and path.is_file() and not path.is_symlink() and path.samefile(original)):
            raise ValueError(f"Expected a Classic link at {path}. Keeping your settings.")
    # If the restore stops halfway through, we'll need these backups to try again.
    with tempfile.TemporaryDirectory(dir=state) as staging:
        for original, path in pending:
            link = Path(staging) / original.name
            os.link(original, link, follow_symlinks=False)
            os.replace(link, path)
    # Save any edits made since switching to Classic, too.
    saved = Path(tempfile.mkdtemp(prefix="zackos-classic-saved-", dir=state.parent))
    state.rename(saved)
    for target in FILES.values():
        (saved / (target + ".original")).unlink()
    return saved


def apply(home):
    wrapper = check(home)
    state = home / STATE
    with tempfile.TemporaryDirectory(dir=state.parent) as staging:
        directory = Path(staging)
        stage(home, directory, wrapper)
        check(home)
        directory.rename(state)
    try:
        for name, target in FILES.items():
            os.replace(state / (target + ".link"), home / name)
    except OSError:
        restore(home)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", nargs="?", choices=("check", "apply", "restore"), default="check")
    args = parser.parse_args()
    home = Path.home().resolve()
    if os.geteuid() == 0 or home.stat().st_uid != os.geteuid():
        parser.error("Run as the desktop user in your own home directory, without sudo.")
    if args.action != "restore" and os.environ.get("XDG_CONFIG_HOME", str(home / ".config")) != str(home / ".config"):
        parser.error("This switch requires the stock ~/.config directory.")
    try:
        if args.action == "check":
            check(home)
            print("Stock i3, Kitty and Zsh settings found. Nothing changed.")
            return
        if args.action == "apply":
            apply(home)
            print(f"Classic enabled. Original settings saved in ~/{STATE}/.")
        else:
            print("Original settings restored. Classic files saved in", restore(home))
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))
    print("Save your work, then sign out and back in.")


if __name__ == "__main__":
    main()
