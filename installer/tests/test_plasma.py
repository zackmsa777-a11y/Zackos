"""Exercise the first-login script with two displays, without a KDE installation."""
import json
from pathlib import Path
import shutil
import subprocess
import unittest


SHARE = Path(__file__).resolve().parents[1] / "desktop/plasma/share"
LAYOUT = SHARE / "plasma/look-and-feel/org.zackos.orbit.desktop/contents/layouts/org.kde.plasma.desktop-layout.js"
# Record the same writeConfig calls that Plasma normally persists in KConfig.
SHELL = """
const panels = [];
class Config {
    constructor(type) { this.type = type; this.values = {}; }
    writeConfig(key, value) { this.values[this.currentConfigGroup.concat(key).join("/")] = value; }
}
class Panel {
    constructor() { this.widgets = []; panels.push(this); }
    addWidget(type) { const w = new Config(type); this.widgets.push(w); return w; }
}
const monitors = [new Config("desktop"), new Config("desktop")];
const api = {Panel, gridUnit: 18, currentActivity: () => "default",
             desktopsForActivity: id => id === "default" ? monitors : []};
require("vm").runInNewContext(require("fs").readFileSync(process.argv[1], "utf8"), api);
console.log(JSON.stringify({panels, monitors}));
"""


@unittest.skipUnless(shutil.which("node"), "requires Node.js for the Plasma script")
class LayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.layout = json.loads(subprocess.check_output(["node", "-e", SHELL, LAYOUT], timeout=10))

    def test_one_fixed_taskbar(self):
        bar, = self.layout["panels"]
        self.assertEqual((bar["location"], bar["lengthMode"]), ("bottom", "fill"))
        self.assertFalse(bar["floating"])
        widgets = {w["type"].removeprefix("org.kde.plasma."): w["values"] for w in bar["widgets"]}
        self.assertEqual(list(widgets), ["kickoff", "pager", "taskmanager", "systemtray",
                                         "digitalclock", "showdesktop"])
        self.assertEqual(widgets["kickoff"]["General/menuLabel"], "Applications")
        self.assertEqual(widgets["taskmanager"]["General/launchers"],
                         ["applications:" + f for f in widgets["kickoff"]["General/favorites"]])
        self.assertFalse(widgets["digitalclock"]["Appearance/showDate"])

    def test_solid_background_on_every_display(self):
        self.assertEqual(len(self.layout["monitors"]), 2)
        for desktop in self.layout["monitors"]:
            self.assertEqual(desktop["wallpaperPlugin"], "org.kde.color")
            self.assertEqual(desktop["values"]["Wallpaper/org.kde.color/General/Color"], "#303438")
