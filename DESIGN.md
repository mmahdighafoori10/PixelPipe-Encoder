# PixelPipe brand system

PixelPipe is a native video-encoding workbench for first-time converters and
editors with repeat batches. Its mood is **playful**: a Dark-Tech / Cinematic
workspace with the energy of original arcade art. Motion is subtle status
feedback. The composition is a shallow full-width banner, an asymmetric
queue/settings workbench, and a persistent run bar.

## Identity

- The in-app lockup pairs a stepped amber P with a mint square representing
  a video packet at the pipe outlet. The drop area repeats that packet at a
  drawn intake, so the two marks form a recognizable family.
- The original film-through-pipeline app icon (PNG/ICO) and original splash
  art are unchanged. The splash is cropped and darkened in the header to keep
  the status legible. Nothing is borrowed from a real game.
- Segoe UI Variable, then Segoe UI, provides Windows-native text. Body is
  10 pt, queue headings 12.5 pt, hero state 24.4 pt. The Major Third scale
  runs from the 8 pt captions through the display size.

## Materials and interaction

- Cool-charcoal surfaces organize the task. Use strong borders on controls,
  subtler borders around panels, and 6 px control / 10–12 px panel corners.
  Layout rhythm follows a 4 px base scale.
- Amber belongs to the primary run action. Mint marks focus, selection and
  success. Warning and error states use warmer colors paired with explicit
  labels. Text, the pressed or checked state, and focus treatment remain
  meaningful without relying on motion or hue alone.
- The queue drop surface uses a drawn intake and a real, keyboard-focusable
  Browse videos button. Hovering the surface highlights the drop target;
  Tab reaches the button, and Enter or Space activates it.
- Qt Fusion renders the platform-style checks and arrows; the palette adapter
  keeps them readable on dark surfaces. Buttons, fields and popup menus use
  the same semantic roles, including disabled, selected, focused, and destructive
  states. The run bar shows progress and text during encoding.
- Header particles are isolated from the UI; the artwork and status remain
  when animation is disabled or reduced by the user or system. Native control
  state changes are instant.

## Token handoff

The [DTCG token source](brand/tokens.json) contains the OKLCH amber ramp,
neutral/signal colors, type, spacing, radius, elevation, motion, and light/dark
semantic and component aliases. The [CSS adapter](brand/theme.css) is a
reference for web or design handoff; the desktop app ships in dark mode only
and uses [the native Qt adapter](src/pixelpipe/styles.py), with no separate
theme asset or new runtime dependency.

Run `python brand/verify.py` from the project root. It checks alias resolution,
CSS/native color parity, and relevant text, action, focus, and control contrast
in both palettes. These are palette-level checks; review the live Qt layout
and keyboard focus at the 980×680 minimum before shipping.
