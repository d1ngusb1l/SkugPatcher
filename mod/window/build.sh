#!/bin/sh
# Builds PatchWindow.exe and GameStart.dll with MinGW-w64, for
# testing without Visual Studio. mod/build.cmd makes the ones that are released: sh mod/window/build.sh FOLDER
set -e
mkdir -p "${1:?output folder}"
out=$(cd "$1" && pwd)
cd "$(dirname "$0")"
work=$(mktemp -d)
i686-w64-mingw32-windres patch_window.rc "$work/resources.o"
i686-w64-mingw32-gcc -std=c99 -Os -Wall -Wextra -municode -mwindows -static -s \
    patch_window.c "$work/resources.o" -o "$out/PatchWindow.exe" -lcomctl32
i686-w64-mingw32-windres game_start.rc "$work/details.o"
i686-w64-mingw32-gcc -std=c99 -Os -Wall -Wextra -shared -static -s game_start.c "$work/details.o" -o "$out/GameStart.dll" \
    -Wl,--kill-at,--dynamicbase,--nxcompat -luser32
rm -r "$work"
