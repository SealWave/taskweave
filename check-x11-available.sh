#!/bin/bash
# Check if X11 session is available and provide installation instructions

echo "═══════════════════════════════════════════════════════════"
echo "  PCOS Recording - X11 Session Check"
echo "═══════════════════════════════════════════════════════════"
echo ""

# Check current session
if [ "$XDG_SESSION_TYPE" = "wayland" ]; then
    echo "Current session: Wayland ⚠️"
    echo "  (Recording won't work - compositor blocks input access)"
    echo ""
elif [ "$XDG_SESSION_TYPE" = "x11" ]; then
    echo "Current session: X11 ✓"
    echo "  (Recording should work!)"
    echo ""
    exit 0
else
    echo "Current session: Unknown ($XDG_SESSION_TYPE)"
    echo ""
fi

# Check if X11 session is installed
echo "Checking for X11 session availability..."
echo ""

if pacman -Q plasma-workspace-x11 &>/dev/null; then
    echo "✓ Plasma X11 session IS installed"
    echo ""
    echo "To switch to X11:"
    echo "  1. Log out (not just lock screen)"
    echo "  2. At login screen, look for session selector"
    echo "     (usually in bottom-left or bottom-right corner)"
    echo "  3. Select 'Plasma (X11)' or 'KDE Plasma (X11)'"
    echo "  4. Enter your password and log in"
    echo "  5. Run PCOS - recording will work!"
    echo ""
elif pacman -Q xorg-server &>/dev/null; then
    echo "✓ Xorg server installed, but Plasma X11 session missing"
    echo ""
    echo "To install Plasma X11 session:"
    echo "  sudo pacman -S plasma-workspace-x11"
    echo ""
else
    echo "✗ X11 not installed"
    echo ""
    echo "To install X11 session support:"
    echo "  sudo pacman -S xorg-server plasma-workspace-x11"
    echo ""
    echo "After installation:"
    echo "  1. Log out"
    echo "  2. Select 'Plasma (X11)' at login screen"
    echo "  3. Log in"
    echo "  4. Run PCOS"
    echo ""
fi

echo "═══════════════════════════════════════════════════════════"
echo "  Why X11?"
echo "═══════════════════════════════════════════════════════════"
echo ""
echo "Wayland blocks direct input device access for security."
echo "This prevents keyloggers but also prevents input recording."
echo ""
echo "Solutions:"
echo "  ✓ Use X11 session (easy, works immediately)"
echo "  ○ Run with sudo (works but not recommended)"
echo "  ○ Implement portal API (future, needs permission dialog)"
echo ""
echo "For more details, see: FINAL_DIAGNOSIS.md"
echo ""
