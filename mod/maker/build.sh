#!/bin/sh
# Builds PatchMaker.exe with MinGW-w64, for testing without Visual Studio.
# mod/build.cmd makes the one that is released: sh mod/maker/build.sh FOLDER
set -e
mkdir -p "${1:?output folder}"
out=$(cd "$1" && pwd)
cd "$(dirname "$0")"
work=$(mktemp -d)
i686-w64-mingw32-windres patch_maker.rc "$work/resources.o"
i686-w64-mingw32-gcc -std=gnu11 -Os -Wall -Wextra -Wno-format-truncation -D__USE_MINGW_ANSI_STDIO=1 -municode -mwindows -static -s \
    -Wl,--large-address-aware patch_maker.c "$work/resources.o" -o "$out/PatchMaker.exe" -lcomctl32 -lcomdlg32 -lole32
rm -r "$work"
