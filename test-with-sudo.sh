#!/bin/bash
# Test if sudo allows evdev to capture events

echo "═══════════════════════════════════════════════════════════"
echo "  Testing Input Capture with Elevated Permissions"
echo "═══════════════════════════════════════════════════════════"
echo ""
echo "This will test if running with sudo allows event capture on Wayland."
echo "If this works, it confirms the issue is compositor blocking, not code bugs."
echo ""
echo "Starting test with sudo (password required)..."
echo "Move mouse and type for 5 seconds after test starts!"
echo ""

cd /home/jaasiel/Documents/Agents/pcos

# Clear old log
rm -f ~/.openadapt/evdev_debug.log

# Run test with sudo
sudo -E .venv/bin/python3 test_device_read.py

echo ""
echo "═══════════════════════════════════════════════════════════"
echo "  Results"
echo "═══════════════════════════════════════════════════════════"
echo ""
echo "If you see 'Event #1, Event #2, ...' above, then:"
echo "  ✓ evdev code works correctly"
echo "  ✓ Problem is Wayland compositor blocking non-root access"
echo "  ✓ Solution: Use X11 session OR run with sudo"
echo ""
echo "If still 'Timeout' messages:"
echo "  ✗ Even sudo doesn't work"
echo "  ✗ May need to investigate compositor-specific issues"
echo ""
