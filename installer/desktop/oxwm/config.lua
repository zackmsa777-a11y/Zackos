-- ZackOS Classic · OxWM
-- Edit ~/.config/oxwm/config.lua and press Super+Shift+R to reload.
local mod = "Mod4"
local super, shift = { mod }, { mod, "Shift" }
local bind = oxwm.key.bind
local tags = { "1", "2", "3", "4", "5" }
local menu = "zackos-panel launcher"
local manual = "kitty -e man oxwm"
local ink, paper, lime = "#202428", "#e6e8ea", "#d8ff62"

oxwm.set_modkey(mod)
oxwm.set_terminal("kitty")
oxwm.set_tags(tags)
oxwm.set_layout("tiling")
oxwm.set_floating_position("center")
oxwm.border.set_width(1)
oxwm.border.set_focused_color("#8297a9")
oxwm.border.set_unfocused_color("#454b50")
oxwm.gaps.set_smart(true)
oxwm.gaps.set_outer(0, 0)
oxwm.gaps.set_inner(2, 2)

-- OxWM draws its own bar. Keep the Classic background and app search.
oxwm.autostart("zackos-panel background '#303438'")
oxwm.set_layout_symbol("tiling", "Tile")
oxwm.set_layout_symbol("monocle", "Monocle")
oxwm.set_layout_symbol("floating", "Float")
oxwm.set_layout_symbol("grid", "Grid")
oxwm.set_layout_symbol("scrolling", "Scroll")
oxwm.set_layout_symbol("dwindle", "Dwindle")
oxwm.bar.set_font("Inter:pixelsize=14")
oxwm.bar.set_scheme_normal("#bbc1c7", ink, ink)
oxwm.bar.set_scheme_occupied(paper, ink, ink)
oxwm.bar.set_scheme_selected("#ffffff", ink, lime)
oxwm.bar.set_scheme_urgent("#ffcdbe", ink, "#ff9674")
oxwm.bar.set_blocks({
    oxwm.bar.block.static({ text = "Applications", color = paper, click = menu }),
    oxwm.bar.block.datetime({
        format = "   {}", date_format = "%a %d %b   %H:%M", interval = 1, color = paper,
    }),
})

bind(super, "Return", oxwm.spawn_terminal())
bind(super, "D", oxwm.spawn(menu))
bind(shift, "D", oxwm.spawn("dmenu_run -i -p Launch -nb '#202428' -nf '#e6e8ea' -sb '#405569' -sf '#ffffff'"))
bind(super, "B", oxwm.spawn("firefox"))
bind(super, "F1", oxwm.spawn(manual))
bind(super, "F2", oxwm.spawn("thunar"))
bind(shift, "Q", oxwm.client.kill())
bind(shift, "R", oxwm.restart())
-- The built-in help stops at Super+Shift+E. The manual tells you what to press next.
bind(shift, "Slash", oxwm.spawn(manual))

-- The keycaps say 1 to 5. OxWM counts tags from zero.
for index, key in ipairs(tags) do
    bind(super, key, oxwm.tag.view(index - 1))
    bind(shift, key, oxwm.tag.move_to(index - 1))
    bind({ mod, "Control" }, key, oxwm.tag.toggleview(index - 1))
end

bind(super, "J", oxwm.client.focus_stack(1))
bind(super, "K", oxwm.client.focus_stack(-1))
bind(shift, "J", oxwm.client.move_stack(1))
bind(shift, "K", oxwm.client.move_stack(-1))
bind(super, "H", oxwm.set_master_factor(-5))
bind(super, "L", oxwm.set_master_factor(5))
bind(super, "F", oxwm.client.toggle_fullscreen())
bind(shift, "Space", oxwm.client.toggle_floating())
bind(super, "Space", oxwm.layout.cycle())
bind(super, "T", oxwm.layout.set("tiling"))
bind(super, "Comma", oxwm.monitor.focus(-1))
bind(super, "Period", oxwm.monitor.focus(1))
bind(shift, "Comma", oxwm.monitor.tag(-1))
bind(shift, "Period", oxwm.monitor.tag(1))

-- Let go of Super+Shift+E, then press E, R, P or L within a second. Esc cancels.
local function session(key, action)
    oxwm.key.chord({ { shift, "E" }, { {}, key } }, action)
end
session("E", oxwm.quit())
session("R", oxwm.spawn("/usr/local/bin/zackos-power reboot"))
session("P", oxwm.spawn("/usr/local/bin/zackos-power poweroff"))
session("L", oxwm.spawn("test -f /etc/pam.d/i3lock && i3lock -c 303438"))
