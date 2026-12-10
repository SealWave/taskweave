#!/usr/bin/env bash
# Launch PCOS with X11 compatibility for input capture
#
# OpenAdapt uses pynput which requires X11 (doesn't work on Wayland).
# This script forces the app to run in XWayland mode.

set -euo pipefail

# Force X11/XWayland mode
export QT_QPA_PLATFORM=xcb
export GDK_BACKEND=x11
export SDL_VIDEODRIVER=x11

# Determine which PCOS executable to run
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if [ -x "$SCRIPT_DIR/dist-electron/linux-unpacked/pcos" ]; then
    echo "✓ Launching PCOS (unpacked build) in X11 mode..."
    exec "$SCRIPT_DIR/dist-electron/linux-unpacked/pcos" "$@"
elif [ -f "$SCRIPT_DIR/dist-electron/PCOS-0.1.0.AppImage" ]; then
    echo "✓ Launching PCOS (AppImage) in X11 mode..."
    chmod +x "$SCRIPT_DIR/dist-electron/PCOS-0.1.0.AppImage"
    exec "$SCRIPT_DIR/dist-electron/PCOS-0.1.0.AppImage" "$@"
else
    echo "❌ PCOS executable not found!"
    echo "   Please build PCOS first: npm run build && npm run dist:linux"
    exit 1
fi
