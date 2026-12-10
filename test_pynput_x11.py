#!/usr/bin/env python3
"""Test pynput on X11 session."""
import time
from pynput import mouse, keyboard

print("Testing pynput on X11...")
print("Move mouse and type for 5 seconds...\n")

events_captured = []

def on_move(x, y):
    events_captured.append(f"mouse_move: {x}, {y}")
    if len(events_captured) <= 5:
        print(f"  Event #{len(events_captured)}: mouse_move")

def on_click(x, y, button, pressed):
    events_captured.append(f"mouse_click: {button} {'pressed' if pressed else 'released'}")
    if len(events_captured) <= 5:
        print(f"  Event #{len(events_captured)}: mouse_click")

def on_press(key):
    events_captured.append(f"key_press: {key}")
    if len(events_captured) <= 5:
        print(f"  Event #{len(events_captured)}: key_press")

mouse_listener = mouse.Listener(on_move=on_move, on_click=on_click)
keyboard_listener = keyboard.Listener(on_press=on_press)

mouse_listener.start()
keyboard_listener.start()

time.sleep(5)

mouse_listener.stop()
keyboard_listener.stop()

print(f"\n✓ Test complete: {len(events_captured)} events captured")
print(f"pynput on X11: {'✓ WORKING' if events_captured else '✗ NOT WORKING'}")
