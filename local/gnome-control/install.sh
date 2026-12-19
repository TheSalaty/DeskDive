#!/bin/sh
set -eu
cd "$(dirname "$0")"
lib="$HOME/.local/lib/deskdive"
ext="$HOME/.local/share/gnome-shell/extensions/deskdive-control@local"
install -d "$lib" "$ext"
for file in capture guard portal control preview bridge; do
    install -m 600 "$file.py" "$lib/$file.py.next"
    mv "$lib/$file.py.next" "$lib/$file.py"
done
for file in metadata.json extension.js; do
    cmp -s "extension/$file" "$ext/$file" || install -m 644 "extension/$file" "$ext/$file"
done
