// Plasma evaluates this on first login or when the user applies the desktop layout.
const pinnedApps = ["org.kde.dolphin.desktop", "org.kde.konsole.desktop", "systemsettings.desktop"];
const bar = new Panel();
bar.location = "top";
bar.height = Math.round(gridUnit * 2.25);
bar.floating = true;

const launcher = bar.addWidget("org.kde.plasma.kickoff");
launcher.currentConfigGroup = ["General"];
launcher.writeConfig("icon", "zackos-orbit");
launcher.writeConfig("menuLabel", "Apps");
launcher.writeConfig("favorites", pinnedApps);
launcher.writeConfig("favoritesDisplay", 1); // List view leaves room for application descriptions.

const pager = bar.addWidget("org.kde.plasma.pager");
pager.currentConfigGroup = ["General"];
pager.writeConfig("displayedText", 0); // Desktop number
pager.writeConfig("showWindowOutlines", false);
bar.addWidget("org.kde.plasma.panelspacer");

const clock = bar.addWidget("org.kde.plasma.digitalclock");
clock.currentConfigGroup = ["Appearance"];
clock.writeConfig("showDate", true);
clock.writeConfig("dateFormat", "custom");
clock.writeConfig("customDateFormat", "ddd d MMM");
clock.writeConfig("dateDisplayFormat", 1); // Beside the time
clock.writeConfig("autoFontAndSize", false);
clock.writeConfig("fontSize", 11);
clock.writeConfig("fontWeight", 500);
bar.addWidget("org.kde.plasma.panelspacer");
bar.addWidget("org.kde.plasma.systemtray");
bar.addWidget("org.kde.plasma.showdesktop");

const dock = new Panel();
dock.location = "bottom";
dock.height = Math.round(gridUnit * 3);
dock.floating = true;
dock.alignment = "center";
dock.lengthMode = "fit";
dock.hiding = "dodgewindows";
const tasks = dock.addWidget("org.kde.plasma.icontasks");
tasks.currentConfigGroup = ["General"];
tasks.writeConfig("launchers", pinnedApps.map(app => "applications:" + app));

for (const desktop of desktopsForActivity(currentActivity())) {
    desktop.wallpaperPlugin = "org.kde.image";
}
