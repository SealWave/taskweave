# Normalized Desktop Pointer Design

## Purpose

Make a user-approved PCOS mouse action land at the intended location on the
screen selected through KDE's Remote Desktop portal. The current diagnostic
uses fixed `960,540` pixels, which only represents a centre on one particular
coordinate space and can move the pointer to an unexpected location on scaled
or multi-monitor desktops.

## Scope

This change affects only typed `mouse_move` and `mouse_click` actions sent by
the trusted desktop broker. It does not add arbitrary mouse access, scripts,
shell commands, filesystem access, network access, browser-profile access, or
any new supported desktop application.

## Action Contract

Mouse actions will use `x_ratio` and `y_ratio`, each a finite decimal in the
closed range `0.0..1.0`. Ratios identify a point in the portal-selected stream:
`(0,0)` is its top-left; `(1,1)` is its bottom-right; `(0.5,0.5)` is its
centre. `mouse_click` continues to require an explicit left, middle, or right
button. Keyboard, screenshot, and Firefox-launch action shapes do not change.

Raw pixel coordinates are not accepted by the public `DesktopAction` model.
This prevents the caller or an agent from having to infer monitor resolution,
scale factor, or portal stream dimensions.

## Portal Translation

After `RemoteDesktop.Start`, the adapter reads the selected stream ID and
mandatory `(width, height)` size supplied by the portal. It rejects missing,
non-integer, zero, negative, or malformed dimensions. Before sending
`NotifyPointerMotionAbsolute`, it translates ratios with:

```
absolute_x = x_ratio * width
absolute_y = y_ratio * height
```

The values stay in the selected portal stream's coordinate space. The adapter
performs exactly one motion and, for a click, one button press/release pair,
then closes the temporary portal session as it does today.

On Windows, the existing native `SendInput` adapter reads the virtual desktop
origin and dimensions once. It converts ratios to that virtual desktop before
performing the existing absolute-`0..65535` mapping. A ratio of `0.5, 0.5`
therefore targets the virtual desktop centre, including desktops whose origin
is negative because a monitor is positioned left or above the primary display.
Invalid Windows virtual desktop dimensions fail before calling `SendInput`.

## User Interface

Desktop Access replaces the hard-coded pointer-centre test with a
`(0.5, 0.5)` typed request. Its text explains that it moves to the centre of
the screen explicitly selected in KDE's consent dialog. Existing approval,
native execution confirmation, audit history, and Emergency Stop controls stay
unchanged.

## Failure Handling and Security

The contract rejects raw `x`/`y`, ratios outside the closed range, and action
fields unrelated to the operation. The KDE adapter fails before any input call
if its stream metadata cannot establish a valid coordinate space. A refused
portal prompt, expired/revoked grant, failed action, or Emergency Stop remains
recorded through the existing broker/run mechanisms. No fallback to `ydotool`,
`pyautogui`, synthetic input devices, or direct desktop sockets is allowed.

## Verification

Unit tests will cover action validation, Windows virtual-desktop conversion,
valid and malformed portal stream metadata, normalized-to-absolute coordinate
translation, and the pointer test payload. The desktop contract, Windows, and
remote-desktop test modules plus the full backend suite must pass. A final
manual KDE test must approve the portal's selected monitor and observe a
centre move; automated tests alone cannot prove the user's compositor honored
real input.
