# Keys and bar button

Freefall has no global key of its own. Add one in your compositor, so that you can always stop it.
`cancel` closes Freefall. `toggle` opens it, or turns its microphone on and off. Pick any keys that are free.

## Hyprland (hyprland.conf)

    bind = SUPER, Escape, exec, ~/.local/opt/freefall/integrations/waybar.sh cancel
    bind = SUPER, grave, exec, ~/.local/opt/freefall/integrations/waybar.sh toggle

With a Lua configuration (hyprland.lua):

    hl.bind("SUPER + Escape", hl.dsp.exec_cmd("~/.local/opt/freefall/integrations/waybar.sh cancel"))
    hl.bind("SUPER + grave", hl.dsp.exec_cmd("~/.local/opt/freefall/integrations/waybar.sh toggle"))

## Sway (~/.config/sway/config)

    bindsym $mod+Escape exec ~/.local/opt/freefall/integrations/waybar.sh cancel
    bindsym $mod+grave exec ~/.local/opt/freefall/integrations/waybar.sh toggle

## Waybar button (optional)

The same script prints the state as JSON when it gets no argument. It needs `jq` and `pactl`.
Add this to the Waybar configuration, and put `custom/freefall` in one of the module lists:

    "custom/freefall": {
        "exec": "~/.local/opt/freefall/integrations/waybar.sh",
        "return-type": "json",
        "interval": 1,
        "on-click": "~/.local/opt/freefall/integrations/waybar.sh toggle",
        "on-click-right": "~/.local/opt/freefall/integrations/waybar.sh cancel"
    }

Style it with `#custom-freefall.recording`, `.starting` and `.idle`.

## Phone service without graphical-session.target

`./install.sh --phone` starts the service with `graphical-session.target`. Some Hyprland and Sway setups never
activate that target. Then add this to the compositor's autostart:

    systemctl --user import-environment WAYLAND_DISPLAY HYPRLAND_INSTANCE_SIGNATURE SWAYSOCK
    systemctl --user restart freefall-phone
