// Plasma reads this on first login and when you reset the desktop layout.
const pinnedApps = ["org.kde.dolphin.desktop", "org.kde.konsole.desktop", "systemsettings.desktop"];
const bar = new Panel();
bar.location = "bottom";
bar.floating = false;
bar.height = Math.max(30, Math.round(gridUnit * 1.8));
bar.lengthMode = "fill";
bar.hiding = "none";

const launcher = bar.addWidget("org.kde.plasma.kickoff");
launcher.currentConfigGroup = ["General"];
launcher.writeConfig("icon", "zackos-orbit");
launcher.writeConfig("menuLabel", "Applications");
launcher.writeConfig("favorites", pinnedApps);
launcher.writeConfig("favoritesDisplay", 1);

const pager = bar.addWidget("org.kde.plasma.pager");
pager.currentConfigGroup = ["General"];
pager.writeConfig("displayedText", 0);
pager.writeConfig("showWindowOutlines", false);

// Use the task manager that shows window titles. Two terminals look identical otherwise.
const tasks = bar.addWidget("org.kde.plasma.taskmanager");
tasks.currentConfigGroup = ["General"];
tasks.writeConfig("launchers", pinnedApps.map(app => "applications:" + app));
tasks.writeConfig("showOnlyCurrentDesktop", true);
bar.addWidget("org.kde.plasma.systemtray");

const clock = bar.addWidget("org.kde.plasma.digitalclock");
clock.currentConfigGroup = ["Appearance"];
clock.writeConfig("showDate", false);
clock.writeConfig("showSeconds", 0);
bar.addWidget("org.kde.plasma.showdesktop");

for (const desktop of desktopsForActivity(currentActivity())) {
    desktop.wallpaperPlugin = "org.kde.color";
    desktop.currentConfigGroup = ["Wallpaper", "org.kde.color", "General"];
    desktop.writeConfig("Color", "#303438");
}
