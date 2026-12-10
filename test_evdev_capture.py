#!/usr/bin/env python3
"""
Standalone test of evdev capture with debug logging.
Run this to verify evdev works before testing the full app.
"""
import sys
import time
sys.path.insert(0, '/home/jaasiel/Documents/Agents/pcos/backend')

from app.input_capture import create_input_listener, InputEvent

print("Starting evdev capture test...")
print("Debug logs will be written to: ~/.openadapt/evdev_debug.log")
print("Move mouse and type for 10 seconds...\n")

events_captured = []

def handle_event(event: InputEvent):
    events_captured.append(event)
    if len(events_captured) <= 5:
        print(f"  Event #{len(events_captured)}: {event.event_type}")

listener = create_input_listener(handle_event)
listener.start()

time.sleep(10)

listener.stop()

print(f"\n✓ Test complete: {len(events_captured)} events captured")
print(f"Check debug log: cat ~/.openadapt/evdev_debug.log")
