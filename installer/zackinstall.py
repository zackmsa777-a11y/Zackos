#!/usr/bin/env python3
"""Install ZackOS from the text console."""
import argparse
from dataclasses import replace
import getpass
import os
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, "/usr/local/lib/zackos-installer")
import accounts
import core
from providers.profile import DEFAULT_INITS, DESKTOPS, INITS, MUSL_CONSOLE, PLASMA, TILING_DESKTOPS, InstallerProfile
from providers.registry import PROVIDERS, validate_profile

PROFILE_FIELDS = ("libc", "package_manager", "init", "bootloader", "desktop")
DESKTOP_LABELS = {"none": "Console only", "i3": "Tiling desktop (X11)", "plasma-x11": "KDE Plasma 6 (X11)",
                  "plasma-wayland": "KDE Plasma 6 (Wayland)",
                  "oxwm": "OxWM dynamic tiling (X11)"}


def ask(prompt, default=None):
    suffix = f" [{default}]" if default else ""
    value = input(f"{prompt}{suffix}: ").strip()
    return value if value else (default or "")


def choose(kind, default, libc="glibc"):
    label = {"libc": "C library", "init": "Init system"}.get(kind, kind.replace("_", " ").capitalize())
    # Number the choices before filtering so hiding one doesn't renumber the rest.
    options = {index: provider for index, provider in enumerate(PROVIDERS[kind], 1)
               if provider.status in ("stable", "experimental")}
    if kind == "init" and libc == "musl":
        providers = {p.name: p for p in PROVIDERS[kind]}
        options = {index: providers[name] for index, name in enumerate(INITS[libc], 1)}
    if kind == "desktop" and libc == "musl":
        index = next(i for i, p in options.items() if p.name == PLASMA["glibc"])
        options[index] = next(p for p in PROVIDERS[kind] if p.name == PLASMA[libc])
    if len(options) == 1:
        index, provider = next(iter(options.items()))
        raw = ask(f"\n{label}  ({index} = {provider.name})", default)
    else:
        print(f"\n{label}")
        for index, provider in options.items():
            note = "Experimental" if provider.status == "experimental" else DESKTOP_LABELS.get(provider.name, "")
            if kind == "libc":
                note = provider.notes
            print(f"  {index}) {provider.name:<12} {note}".rstrip())
        raw = ask("Choice", default)
    if kind == "libc" and raw.lower() == "gnu":
        return "glibc"
    if raw == "back" or any(provider.name == raw for provider in options.values()):
        return raw
    if raw.isdecimal() and (number := int(raw)) in options:
        return options[number].name
    raise ValueError(f"{label} unavailable. Choose a listed name or number.")


def choose_profile(previous=None):
    print("\n1 of 3   System")
    print("Enter a number or name. Press Enter to keep the value in brackets.")
    print("Use back at menus or the erase prompt. Ctrl+C cancels setup.")
    values = (previous or InstallerProfile(init=DEFAULT_INITS["glibc"])).to_dict()
    inits = DEFAULT_INITS.copy()
    inits[values["libc"]] = values["init"]
    kind = "desktop" if previous else "libc"
    while True:
        fields = ("libc", "init", "desktop") if values["libc"] == "musl" else PROFILE_FIELDS
        choice = choose(kind, values[kind], values["libc"])
        if choice == "back":
            kind = fields[max(0, fields.index(kind) - 1)]
            continue
        values[kind] = choice
        if kind == "libc":
            if values["desktop"] in PLASMA.values():
                values["desktop"] = PLASMA[choice]
            values["init"] = inits[choice]
            values["package_manager"] = MUSL_CONSOLE.package_manager if choice == "musl" else "nix"
            kind = "init" if choice == "musl" else "package_manager"
        elif kind == "desktop":
            return InstallerProfile(**values)
        else:
            if kind == "init":
                inits[values["libc"]] = choice
            kind = fields[fields.index(kind) + 1]


def prepare_profile(profile):
    while True:
        errors = validate_profile(profile, require_implemented=True)
        if errors:
            raise ValueError("\n".join(errors))
        if profile.libc == "musl" or (profile.desktop == "none" and profile.init == "sysvinit") or core.bundled_desktop(profile):
            return profile
        print("\nThis setup needs internet access. Checking the Nix package cache...")
        try:
            core.check_package_cache()
            return profile
        except core.InstallError as exc:
            print(exc)
            print("Choose console for offline setup with SysVinit and no desktop.")
            action = ask("Choose retry, proxy, console, back or abort", "abort")
            if action == "console":
                profile = replace(profile, desktop="none", init="sysvinit")
            elif action == "back":
                profile = choose_profile(profile)
            elif action == "proxy":
                proxy = getpass.getpass("Proxy URL (hidden): ").strip()
                os.environ.update(https_proxy=proxy, http_proxy=proxy)
            elif action != "retry":
                return None


def disk_label(disk):
    return f'{disk["path"]}  {disk["bytes"] / 1024**3:.1f} GiB  {disk["model"]}'


def choose_disk():
    disks = core.disk_inventory()
    if not disks:
        raise core.InstallError("No available disks. Check that the destination is connected and unmounted.")
    print("\n2 of 3   Destination")
    choices = {str(i): disk for i, disk in enumerate(disks, 1)}
    for i, disk in choices.items():
        print(f"  {i}) {disk_label(disk)}")
    raw = ask("Disk number or back to change the system", "1" if len(disks) == 1 else None)
    if raw == "back":
        return None
    if raw not in choices:
        raise core.InstallError(f"Choose a disk number from 1 to {len(disks)}.")
    return choices[raw]


def choose_destination(profile):
    while True:
        destination = choose_disk()
        if destination is None:
            return None
        print(f"\n  Disk      {disk_label(destination)}")
        print(f"  System    LFS  /  {profile.libc}  /  {profile.package_manager}"
              f"  /  {profile.init}  /  {profile.bootloader}")
        print(f"  Desktop   {profile.desktop}  /  {DESKTOP_LABELS[profile.desktop]}")
        print("\nInstallation will erase every partition and all data on this disk.")
        answer = ask(f'Erase {destination["path"]} and install ZackOS? (yes/no/back)', "no").lower()
        if answer in ("yes", "y"):
            return destination
        if answer != "back":
            print("Cancelled. No disk was changed.")
            sys.exit(0)


def read_password(account, libc="glibc"):
    prompt = "Root password" if account == "root" else f"Password for {account}"
    password = getpass.getpass(prompt + ": ")
    accounts.check_password(password, libc)
    if password != getpass.getpass(f"Confirm {account} password: "):
        raise ValueError(f"The passwords for {account} do not match.")
    return password


def read_accounts(profile):
    print("\n3 of 3   Computer and accounts")
    hostname = ask("Hostname", "zackos")
    accounts.check_hostname(hostname)
    root_password = read_password("root", profile.libc)
    if profile.desktop == "none":
        username = ask("Regular username (press Enter to skip)")
        if not username:
            return hostname, root_password, None, None
    else:
        username = ask("Desktop username for the sign-in screen", "zack")
    accounts.check_username(username, core.base_source())
    if profile.libc == "musl" and profile.desktop == "none":
        print("For administration, sign in as root on a separate console (Alt+F2).")
    elif profile.libc == "musl":
        print("Use your login password for sudo. The root account has a separate password.")
    else:
        print("Use your account password for sudo and the root password for su.")
    return hostname, root_password, username, read_password(username, profile.libc)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-reboot", action="store_true", help="stay in the live system after installing i3 or OxWM")
    args = parser.parse_args()
    print("=" * 68)
    print(" Install ZackOS")
    print(" Back up your files first. Erasing a disk cannot be undone.")
    print("=" * 68)

    profile = destination = None
    try:
        while destination is None:
            profile = prepare_profile(choose_profile(profile))
            if profile is None:
                print("Cancelled. No disk was changed.")
                return
            destination = choose_destination(profile)
        hostname, root_password, username, user_password = read_accounts(profile)
    except (KeyboardInterrupt, EOFError):
        print("\nCancelled. No disk was changed.")
        sys.exit(130)
    except (ValueError, core.InstallError, OSError, subprocess.SubprocessError) as exc:
        print(f"\n{exc}\nNo disk was changed.")
        sys.exit(1)

    print(f'\nInstalling ZackOS on {destination["path"]}. Keep the computer powered on.')
    try:
        core.full_install(
            disk=destination["path"],
            identity=destination["identity"],
            hostname=hostname,
            root_password=root_password,
            username=username,
            user_password=user_password,
            profile=profile,
        )
    except (core.InstallError, OSError, subprocess.SubprocessError) as exc:
        print(f"\nInstall FAILED: {exc}")
        sys.exit(1)

    live_media = "zackos.live=1" in Path("/proc/cmdline").read_text().split()
    if profile.desktop in TILING_DESKTOPS and live_media and not args.no_reboot:
        print(f"Restarting into ZackOS. Sign in as {username} to open {DESKTOPS[profile.desktop]}.", flush=True)
        subprocess.run(["sync"], check=True)
        if subprocess.run(["/sbin/shutdown", "-r", "now"]).returncode:
            print("Automatic restart failed. Reboot into the installed disk.")
    else:
        print(f'Boot from {destination["path"]} and sign in as {username or "root"}.')


if __name__ == "__main__":
    main()
