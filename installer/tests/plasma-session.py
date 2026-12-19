"""Inspect the running desktop over its user's Plasma session bus."""
import json
import os
from pathlib import Path
import pwd
import shutil
import subprocess
import sys

account = pwd.getpwnam("tester")
pid = subprocess.check_output(["pgrep", "-o", "-u", account.pw_name, "-f", "/[.]?plasmashell(-wrapped)?( |$)"], text=True).strip()
environment = Path(f"/proc/{pid}/environ").read_bytes().split(b"\0")
os.initgroups(account.pw_name, account.pw_gid)
os.setgid(account.pw_gid)
os.setuid(account.pw_uid)
os.environ.clear()
for entry in environment:
    if b"=" in entry:
        key, value = entry.split(b"=", 1)
        os.environb[key] = value
os.chdir(account.pw_dir)


def plasma(method, *args):
    return subprocess.check_output(["dbus-send", "--session", "--print-reply=literal",
                                    "--dest=org.kde.plasmashell", "/PlasmaShell",
                                    "org.kde.PlasmaShell." + method, *args], text=True).strip()


def setting(file, group, key):
    reader = shutil.which("kreadconfig6") or next(Path("/nix/store").glob("*/bin/kreadconfig6"))
    return subprocess.check_output([reader, "--file", file, "--group", group, "--key", key], text=True).strip()


if sys.argv[1] == "layout":
    theme = (Path.home() / ".config/kdedefaults/package").read_text().strip()
    assert theme == "org.zackos.orbit.desktop", theme
    assert setting("kdeglobals", "General", "ColorScheme") == "ZackOSOrbit"
    assert setting("konsolerc", "Desktop Entry", "DefaultProfile") == "ZackOS Orbit.profile"
    layout = json.loads(plasma("evaluateScript", """string:print(JSON.stringify(panels().map(p => ({
        edge: p.location, height: p.height, floating: p.floating, length: p.lengthMode,
        widgets: p.widgets().map(w => {
            w.currentConfigGroup = ["General"];
            return {type: w.type, icon: w.readConfig("icon", ""), launchers: w.readConfig("launchers", [])};
        })
    }))))"""))
    print(json.dumps(layout), flush=True)
    assert len(layout) == 1, layout
    bar = layout[0]
    assert bar["edge"] == "bottom" and not bar["floating"] and bar["length"] == "fill", bar
    assert bar["height"] >= 30, bar
    widgets = {w["type"]: w for w in bar["widgets"]}
    assert widgets["org.kde.plasma.kickoff"]["icon"] == "zackos-orbit"
    for widget in ("pager", "digitalclock", "systemtray", "showdesktop"):
        assert "org.kde.plasma." + widget in widgets, widgets
    assert "org.kde.plasma.icontasks" not in widgets
    wallpapers = json.loads(plasma("evaluateScript",
        "string:print(JSON.stringify(desktopsForActivity(currentActivity()).map(d => d.wallpaperPlugin)))"))
    assert set(wallpapers) == {"org.kde.color"}, wallpapers
    pins = widgets["org.kde.plasma.taskmanager"]["launchers"]
    for app in ("org.kde.dolphin", "org.kde.konsole", "systemsettings"):
        assert "applications:" + app + ".desktop" in pins, pins
elif sys.argv[1] == "launcher":
    plasma("activateLauncherMenu")
elif sys.argv[1] == "konsole":
    subprocess.Popen(["konsole", "--separate"], start_new_session=True, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
else:
    raise ValueError("Unknown session check")
