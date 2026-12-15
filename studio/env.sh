#!/bin/bash
set -e
export PATH=$PWD/bin/usr/bin:$PATH
export PYTHONPATH="$PWD/libs"
export XAUTHORITY="${XAUTHORITY:-}"
export HOME=$(mktemp -d)
unset XAUTHORITY
mkdir -p "$HOME/.config/gsimplecal" "$HOME/.config/gtk-3.0" "$HOME/Desktop"
printf 'close_on_unfocus = 0\nmainwindow_position = center\nshow_week_numbers = 0\n' > "$HOME/.config/gsimplecal/config"
echo 'calendar { font: 26px Sans; padding: 10px; } textview { font: 21px monospace; }' > "$HOME/.config/gtk-3.0/gtk.css"
export GTK_THEME=Adwaita:dark
exec xvfb-run -a -s "-screen 0 1280x720x24 -nolisten tcp" dbus-run-session -- "$@"
