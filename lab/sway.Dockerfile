# What the Sway probe needs: a headless Sway, two terminals and the bar's system packages. Used by sway.sh.
FROM debian:13
RUN apt-get update && apt-get install -y --no-install-recommends \
    sway swaylock foot grim wtype wl-clipboard jq dbus xwayland procps xdg-utils fonts-dejavu-core libxkbcommon0 libwayland-client0 \
    python3-gi python3-gi-cairo python3-cairo python3-numpy python3-pil gir1.2-gtk-3.0 gir1.2-gtklayershell-0.1 adwaita-icon-theme librsvg2-common \
    && rm -rf /var/lib/apt/lists/*
