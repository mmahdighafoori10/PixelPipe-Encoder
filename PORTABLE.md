# PixelPipe Encoder — Portable package

1. Extract the entire `PixelPipe-Encoder-Portable-0.4.0.zip` archive.
2. Keep both executables and the `_internal` folder together.
3. Run `PixelPipeEncoder.exe`; no application installation is required.

Preferences use the current user's Windows settings. When needed, PixelPipe
automatically installs FFmpeg and ffprobe in Local AppData on first launch.
Internet access is needed for this download. You can instead choose an existing
bin folder under **Manage**. This keeps the release ZIP small and
allows the same extracted app folder to be replaced during upgrades.

If FFmpeg is already installed and available through `PATH`, PixelPipe uses it
instead of downloading another copy.

The portable EXE is currently unsigned, so Windows SmartScreen may display an
`Unknown publisher` warning. Verify the ZIP's SHA-256 value against the release
`SHA256SUMS.txt` before running it.

