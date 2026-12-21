# Changelog

## 0.4.0

- Add source-aware size estimates, percentage targets, a default size guard and a single budget retry from the source. Never archive a source for an equal or larger output.
- Support MP4/M4V, MKV and WebM, nine video codecs, video stream copy, adjustable audio rates and the Compact AV1, Keep picture and WebM presets.
- Separate video muting from notification muting, including an alert toggle available while encoding.
- Refresh the PixelPipe mark, queue, controls and status colors. Keep adaptive motion and a static option.
- Expose compression settings and results over the opt-in MCP bridge. Clean up the desktop window before Qt exits.

## 0.3.0

- Restore 10.5-style per-format encoding in **Classic 10.5 · Auto**, with source timing, resolution, quality and mute controls. Probe real NVENC hardware and fall back to x264.
- Select new, previously encoded, selected, unfinished or format-specific videos. Import additional drops during analysis. Folder discovery ignores generated outputs and archived inputs.
- Show per-file speed, remaining time and overall progress. Use F9 for the output directory and F10 to pause or resume while PixelPipe has focus.
- Add original sound cues, per-event controls, a volume slider and adaptive pixel motion. Open the last destination when all jobs succeed, unless disabled.
- Verify temporary outputs before publishing. Number duplicate names and offer recycling of unchanged archived originals only after explicit confirmation. Write a timestamped report for each run.
- Detect FFmpeg in the background on launch. When missing, start a cancellable download on Windows, check the archive checksum and both executables before installation, and offer retry and manual recovery.

## 0.2.0

- Drop local files and folders onto the queue, including its scrolled table and header. Encoding locks the queue against accidental imports and removal.
- Use Delete or Backspace on selected rows. Editing the custom frame-rate field keeps the selection intact.
- Preview the output settings, apply presets, and follow each file through encoding, verification, and completion.
- Connect an MCP client through the optional local Agent Hub. Start requests require approval by default.

## macOS preview

- Added native Apple Silicon and Intel app/DMG builds on macOS runners.
- Added Finder-compatible FFmpeg discovery and automatic setup via existing Homebrew.
- Added macOS Application Support paths, a native app icon, and platform-specific help.
- Added packaged GUI smoke checks and real encoding checks for both Mac architectures.
- The initial Mac preview uses CPU x264 and is not Apple-notarized.

## 0.1.0 — Initial release

- Added a queue-based Windows desktop interface.
- Added FFprobe metadata detection, including 4K and fractional/VFR frame rates.
- Added source, 2160p, 1080p, and 720p output resolution choices.
- Added source timing, fixed frame-rate, quality, encoder, and audio controls.
- Added NVIDIA NVENC with CPU x264 fallback.
- Added pause, resume, skip, cancel, completion sounds, and verified outputs.
- Added automatic FFmpeg discovery and SHA-256-verified per-user installation.
- Added Windows installer and portable ZIP distributions.
