#!/usr/bin/env bash
# Menu actions and Waybar: toggle and cancel act, no argument prints the state as JSON. See README.md here.
set -eu
unit=freefall-guide.service
case ${1:-status} in
    toggle)
        "$HOME/.local/bin/freefall-gui"
        exec systemctl --user kill --kill-whom=main --signal=USR1 "$unit" ;;
    cancel) exec systemctl --user stop "$unit" ;;
esac
if ! systemctl --user is-active --quiet "$unit"; then
    echo '{"text":"○","class":"idle","tooltip":"Freefall · Click to start voice"}'
elif timeout 1 pactl -f json list source-outputs | jq -e 'any(.[]; .properties["application.name"] == "Freefall Voice" and .corked == false and .mute == false)' >/dev/null; then
    if [[ "$(cat "$XDG_RUNTIME_DIR/freefall-guide/status" 2>/dev/null)" = Standby* ]]; then
        name=$(cat ~/.config/freefall/guide-name 2>/dev/null || echo Freefall)
        echo '{"text":"●","class":"recording","tooltip":"Freefall on standby · Say “'"$name"'” or click to mute · Right-click to close"}'
    else
        echo '{"text":"●","class":"recording","tooltip":"Freefall recording · Click to stop listening · Right-click to close"}'
    fi
else
    state=$(cat "$XDG_RUNTIME_DIR/freefall-guide/status" 2>/dev/null || echo Starting)
    case "$state" in
        "Ready"|"Voice only"|"Muted") icon=○; class=idle ;;
        *) icon=◌; class=starting ;;
    esac
    jq -cn --arg text "$icon" --arg class "$class" --arg state "$state" \
        '{text:$text,class:$class,tooltip:("Freefall · "+$state+" · Click to toggle voice · Right-click to close")}'
fi
