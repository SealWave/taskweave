#!/bin/bash
# Complete debug test for PCOS recording

echo "════════════════════════════════════════════════════════════════"
echo "  PCOS Recording Debug Test"
echo "════════════════════════════════════════════════════════════════"
echo ""

# Step 1: Clear old logs
echo "Step 1: Clearing old debug logs..."
rm -f ~/.openadapt/evdev_debug.log ~/.openadapt/record_worker_debug.log
echo "   ✓ Logs cleared"
echo ""

# Step 2: Run standalone test
echo "Step 2: Testing standalone evdev capture..."
echo "   Please move mouse and type for 10 seconds..."
echo ""
cd /home/jaasiel/Documents/Agents/pcos
.venv/bin/python3 test_evdev_capture.py
echo ""

# Step 3: Check if standalone worked
if [ -f ~/.openadapt/evdev_debug.log ]; then
    event_count=$(grep -c "Event #" ~/.openadapt/evdev_debug.log 2>/dev/null || echo "0")
    if [ "$event_count" -gt "0" ]; then
        echo "   ✓ Standalone test: PASSED ($event_count events)"
    else
        echo "   ✗ Standalone test: FAILED (no events)"
    fi
else
    echo "   ✗ Standalone test: FAILED (no log file)"
fi
echo ""

# Step 4: Show what to do next
echo "════════════════════════════════════════════════════════════════"
echo "  Next: Test Full PCOS Recording"
echo "════════════════════════════════════════════════════════════════"
echo ""
echo "1. Launch PCOS:"
echo "   ./dist-electron/linux-unpacked/pcos"
echo ""
echo "2. In PCOS app:"
echo "   - Go to 'Captures' section"
echo "   - Click 'Start Recording'"
echo "   - Move mouse and type for 10 seconds"
echo "   - Click 'Stop Recording'"
echo ""
echo "3. After recording, run:"
echo "   ./check-recording.sh"
echo ""
echo "4. Share the logs:"
echo "   cat ~/.openadapt/evdev_debug.log"
echo "   cat ~/.openadapt/record_worker_debug.log"
echo ""
