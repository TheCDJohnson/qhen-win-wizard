#!/usr/bin/env bash
# Launch the Q-HEN GUI server in a window, keeping the window open afterwards so
# any error stays readable. Kept as a file so the Windows launcher doesn't have
# to pass a complex quoted command (which broke argument parsing).
pkill -f gui_server.py 2>/dev/null
sleep 0.3
python3 "$HOME/qhen-win-wizard/scripts/gui_server.py"
echo
echo "[server stopped - you can close this window if you are finished]"
read -n1 -r -p "Press any key to close..."
