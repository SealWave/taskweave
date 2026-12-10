#!/bin/bash
# Quick script to check PCOS recording debug status

echo "=== PCOS Recording Debug Check ==="
echo ""

echo "1. Latest Recording Session:"
latest_db=$(find ~/.openadapt/captures -name "recording.db" -type f 2>/dev/null | sort | tail -1)
if [ -n "$latest_db" ]; then
    echo "   Path: $latest_db"
    session_dir=$(dirname "$latest_db")
    echo "   Session: $(basename "$session_dir")"
    
    # Check if marker file exists
    if [ -f "$session_dir/NEW_CAPTURE_USED.txt" ]; then
        echo "   ✓ New capture system was used"
    else
        echo "   ✗ Old capture system (or error)"
    fi
    
    # Count events
    event_count=$(sqlite3 "$latest_db" "SELECT COUNT(*) FROM action_event;" 2>/dev/null | tr -d '│├─┤╭╮╯╰' | xargs)
    echo "   Events captured: $event_count"
else
    echo "   No recordings found"
fi

echo ""
echo "2. Debug Logs:"
if [ -f ~/.openadapt/evdev_debug.log ]; then
    lines=$(wc -l < ~/.openadapt/evdev_debug.log)
    echo "   evdev_debug.log: $lines lines"
    echo "   Last 5 lines:"
    tail -5 ~/.openadapt/evdev_debug.log | sed 's/^/     /'
else
    echo "   evdev_debug.log: Not found"
fi

echo ""
if [ -f ~/.openadapt/record_worker_debug.log ]; then
    lines=$(wc -l < ~/.openadapt/record_worker_debug.log)
    echo "   record_worker_debug.log: $lines lines"
    echo "   Last 5 lines:"
    tail -5 ~/.openadapt/record_worker_debug.log | sed 's/^/     /'
else
    echo "   record_worker_debug.log: Not found"
fi

echo ""
echo "3. Device Access Test:"
cd /home/jaasiel/Documents/Agents/pcos
device_count=$(.venv/bin/python3 -c "import evdev; print(len([evdev.InputDevice(p) for p in evdev.list_devices()]))" 2>/dev/null)
if [ $? -eq 0 ]; then
    echo "   ✓ evdev can access $device_count devices"
else
    echo "   ✗ evdev cannot access devices"
fi

echo ""
echo "=== Commands ==="
echo "Clear logs:        rm ~/.openadapt/evdev_debug.log ~/.openadapt/record_worker_debug.log"
echo "Test standalone:   cd /home/jaasiel/Documents/Agents/pcos && .venv/bin/python3 test_evdev_capture.py"
echo "Launch PCOS:       ./dist-electron/linux-unpacked/pcos"
echo "Check this again:  ./check-recording.sh"
