#!/bin/bash
# Wrapper script to preserve environment variables when running with pkexec

# Preserve important environment variables
export DISPLAY="${DISPLAY:-:0}"
export XAUTHORITY="${XAUTHORITY:-$HOME/.Xauthority}"
export WAYLAND_DISPLAY="${WAYLAND_DISPLAY}"
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR}"
export XDG_SESSION_TYPE="${XDG_SESSION_TYPE}"
export HOME="${HOME}"
export USER="${USER}"

# Run the Python worker with all arguments
exec "$@"
