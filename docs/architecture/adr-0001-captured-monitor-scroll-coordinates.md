# ADR-0001: Versioned capture coordinates for desktop scroll

## Status

Accepted for the bounded monitor-pixel path; window-scoped and scaled captures remain manual review.

## Context

OpenAdapt action rows retain mouse coordinates and scroll deltas, and the recording row retains monitor dimensions and pixel ratio. PCOS previously retained only the deltas and rendered coordinates into a display string. The typed desktop scroll runner already requires before/after screenshots and independent direction verification, but it could not target the captured pointer location.

## Decision

Carry `CaptureScreenGeometry` schema version 1 and numeric pointer coordinates from ingestion through pipeline persistence. Compile a captured scroll only when the geometry is a full-monitor `monitor_pixels` frame, the pixel ratio is exactly 1, coordinates are in bounds, and the scroll delta is finite and nonzero. Emit an exact normalized pointer target and a screenshot → scroll → screenshot → verifier sequence. Keep all other capture shapes as manual-review stops.

The XDG Remote Desktop adapter maps normalized ratios using the approved stream's logical dimensions. The Windows adapter maps the same ratios through the virtual desktop metrics. A targeted scroll is bound to its exact coordinates by the existing action hash and permission grant.

## Alternatives considered

- Replay raw pixel coordinates: rejected because desktop resolution and compositor coordinate spaces can differ.
- Guess scaling for HiDPI or window-scoped recordings: rejected because an incorrect target could act on an unrelated control.
- Keep all scrolls manual: safe, but leaves useful capture location and screen metadata unused even when a validated monitor coordinate frame is available.

## Consequences

- Older pipelines remain readable; missing geometry causes the compiler to stop for review.
- Full-monitor 1x scroll captures can be compiled and independently verified.
- HiDPI captures remain uncompiled until the coordinate scaling contract is verified against runtime screen geometry.
- Window-scoped captures remain uncompiled until window bounds and coordinate origins are retained end to end.
- Adapter contract tests prove coordinate mapping, but they do not prove a live KDE/Windows scroll target. Packaged desktop acceptance is still required.
