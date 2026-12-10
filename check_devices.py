#!/usr/bin/env python3
import evdev

devices = [evdev.InputDevice(p) for p in evdev.list_devices()]
print(f'Total devices: {len(devices)}')
print('\nKeyboard/Mouse devices:')
for dev in devices:
    caps = dev.capabilities(verbose=False)
    has_keys = 1 in caps
    has_rel = 2 in caps
    if has_keys or has_rel:
        print(f'  {dev.path}: {dev.name}')
        print(f'    Keys={has_keys}, Rel={has_rel}')
