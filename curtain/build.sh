#!/bin/sh
set -eu
xml=/usr/share/wayland-protocols/staging/ext-idle-notify/ext-idle-notify-v1.xml
wayland-scanner client-header "$xml" idle.h
wayland-scanner private-code "$xml" idle.c
cc -Wall -O2 curtain.c idle.c -lwayland-client -o curtain
