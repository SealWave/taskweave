#!/usr/bin/env bash
# Start the current workspace build of PCOS (Angular plus Electron).
set -euo pipefail

# Force X11 mode for input capture compatibility (OpenAdapt/pynput requires X11)
export QT_QPA_PLATFORM=xcb
export GDK_BACKEND=x11

PROJECT_DIR="/home/jaasiel/Documents/Agents/pcos"
cd "$PROJECT_DIR"
exec npm run dev
