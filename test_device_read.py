#!/usr/bin/env python3
import evdev
import select
import time

# Try to read from keyboard device
dev = evdev.InputDevice('/dev/input/event4')
print(f'Opened device: {dev.name}')
print(f'Device fd: {dev.fd}')
print('Waiting 5 seconds for keyboard input... (TYPE SOMETHING!)')
print()

start = time.time()
event_count = 0
while time.time() - start < 5:
    r, w, x = select.select([dev.fd], [], [], 0.5)
    if r:
        print(f'Select returned readable! Reading events...')
        for event in dev.read():
            event_count += 1
            print(f'  Event #{event_count}: type={event.type} code={event.code} value={event.value}')
    else:
        print('  Timeout (no events)')

print(f'\nDone - captured {event_count} events')
