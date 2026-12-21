# PixelPipe Encoder

PixelPipe Encoder is a local video compressor with an original pixel-arcade
interface. The Windows app is stable; separate Android and macOS previews
are available below. Keep the source resolution and frame rate, or pick
your own. The default size guard saves only smaller outputs.

![PixelPipe Encoder 0.4.0: the video queue, Smart Compression controls, and animated pixel-pipe header](docs/ui-preview.png)

## Download

### Windows 10/11 x64 · stable

[PixelPipe Encoder 0.4.0](https://github.com/mmahdighafoori10/PixelPipe-Encoder/releases/tag/v0.4.0)

- [Windows installer (.exe)](https://github.com/mmahdighafoori10/PixelPipe-Encoder/releases/download/v0.4.0/PixelPipe-Encoder-Setup-0.4.0.exe) — installs PixelPipe with a Start menu shortcut and uninstaller.
- [Windows portable (.zip)](https://github.com/mmahdighafoori10/PixelPipe-Encoder/releases/download/v0.4.0/PixelPipe-Encoder-Portable-0.4.0.zip) — extract the entire folder, then run `PixelPipeEncoder.exe`.
- [SHA-256 checksums](https://github.com/mmahdighafoori10/PixelPipe-Encoder/releases/download/v0.4.0/PixelPipe-Encoder-v0.4.0-SHA256SUMS.txt) — verify either package before running it.

The Windows builds are unsigned, so SmartScreen may show an `Unknown publisher`
warning. PixelPipe checks for FFmpeg on first launch and can download it into
your user profile if missing.

### Android 10+ · alpha preview

[PixelPipe for Android 0.1.0-alpha01](https://github.com/mmahdighafoori10/PixelPipe-Encoder/releases/tag/android-v0.1.0-alpha01) is a separate app
with a Persian and English interface, local encoding, and MP4 output.

- [Installable Android APK](https://github.com/mmahdighafoori10/PixelPipe-Encoder/releases/download/android-v0.1.0-alpha01/PixelPipe-Android-0.1.0-alpha01-debug.apk) — a debug-signed test build, not a Play Store release.
- [Android source ZIP](https://github.com/mmahdighafoori10/PixelPipe-Encoder/releases/download/android-v0.1.0-alpha01/PixelPipe-Android-0.1.0-alpha01-source.zip) · [SHA-256 checksums](https://github.com/mmahdighafoori10/PixelPipe-Encoder/releases/download/android-v0.1.0-alpha01/PixelPipe-Android-0.1.0-alpha01-SHA256SUMS.txt)
- [Install and test guide](android/README.md) · [Architecture in Persian](android/ARCHITECTURE.fa.md)

The APK builds successfully and passes local checks, but the media engine
has not yet been verified on a real phone. Start with a short SDR MP4.

### macOS · preview

Download the native Apple Silicon (`arm64`) or Intel (`x86_64`)
DMG from the [macOS preview release](https://github.com/mmahdighafoori10/PixelPipe-Encoder/releases/tag/macos-preview-0.1.0).
Both packages are built by the [Build macOS DMG workflow](https://github.com/mmahdighafoori10/PixelPipe-Encoder/actions/workflows/macos.yml).
See [MACOS.md](MACOS.md) for installation, FFmpeg setup, and preview limitations.

## Clone the source

```powershell
git clone https://github.com/mmahdighafoori10/PixelPipe-Encoder.git
cd PixelPipe-Encoder
```

GitHub also provides a source ZIP through **Code > Download ZIP**.

## Desktop features

- Drag-and-drop files and folders into an encoding queue.
- Detect 4K, display resolution, rotation, fractional/VFR timing, codecs, and audio.
- Keep source resolution or choose 2160p, 1080p, or 720p without accidental upscaling.
- Preserve source timing or choose a fixed/custom frame rate.
- High, Balanced, and Small quality profiles.
- NVIDIA NVENC acceleration with automatic CPU x264 fallback.
- Keep compatible audio, convert it to AAC, or remove the audio track completely.
- Pause/resume, skip the current video, cancel, and verify completed outputs.
- Find an existing FFmpeg installation or securely download one with SHA-256 verification.
- English recovery guidance, official links, folder selection, and copyable diagnostics.

### Using 0.4.0

**Smart Compression** estimates each source separately. Keep **Never increase
file size** on (the default) to reject files that are not strictly smaller.
Auto can keep an already compact source unchanged. A percentage target sets
a hard maximum for the complete file, including audio and container overhead.
If possible, PixelPipe retries once from the original with a lower video
bitrate. **Kept original** means no new file was saved. More aggressive
targets may reduce detail. **Quality only** disables size retries; turn the
guard off separately if larger outputs are intentional, e.g. for FFV1.

- **Keep picture · AAC 96k** copies the compatible video stream without
  re-encoding it. Only audio is converted. Use **Mute video** to remove audio
  from the exported file, or **Mute alerts** to silence PixelPipe itself.
- **Compact AV1** preserves resolution and timing and uses software AV1.
  Check playback support on older devices. **WebM · VP9** is another option.
- Choose MP4, M4V, MKV or WebM, then a compatible video codec. Available
  encoders depend on the FFmpeg build. MKV offers all nine codec options.

Select **Classic 10.5 · Auto** for the legacy profile. At Balanced quality, MOV,
WebM, MKV, MTS and M2TS use x264 medium/CRF 23 and AAC 128k. Other inputs try
NVENC p4/QP 23, with x264 fallback. Classic uses `_compress.mp4`; standard
profiles use `_encoded` followed by the chosen extension. Existing files are never overwritten.

The queue filter switches between ready videos, new files, existing outputs,
selected rows, retries and formats. **Select…** accepts `1,3-5,last`. Hover
over a size for the source bitrate breakdown and the estimate or target.
Press **F9** to reveal the output folder or **F10** to pause/resume while the
app has focus. **Delete** removes rows only, not the files on disk.

**Sound & motion** controls the volume and separate cues for the halfway point
of each video, file verification and queue completion. Auto animation adapts
to available resources, battery power, CPU load and system motion preferences.
Opening the final destination on complete success can be turned off here.

**Report** shows the last run, actual sizes, individual errors and destinations.
A timestamped text report is saved beside the first successful output, or in
the app logs when no destination is available. Moving originals into
`old_files` is optional under **Show advanced settings** and only applies
to verified, smaller outputs. Archived files are only offered for
recycling with confirmation after checking they and their outputs are unchanged.

FFmpeg is not embedded in the repository or release. On Windows, PixelPipe
automatically downloads the essentials build on first launch if needed, into the current user's Local AppData;
administrator access is not required. On macOS, PixelPipe detects Homebrew/local
installations and can run `brew install ffmpeg` when Homebrew is already set up.

## Local MCP integration

Open **MCP: Off** in the header, select **Enable MCP**, then select **Copy MCP
Config JSON**. Paste the `pixelpipe` entry into your client's stdio MCP
configuration. Keep the PixelPipe window running. The local endpoint is
specific to this session, so copy a new entry after restarting the app or MCP.
An already configured local Codex bridge instead follows the last packaged
window in which you enabled MCP. The connection is off by default.

The connected client can add local videos, pick encoding settings, read the
queue, and request a run. PixelPipe asks for approval before starting by
default. Agent runs leave the original videos in place. Disable MCP when you
want to disconnect clients.

## Development

Requirements: Windows 10/11 x64 and Python 3.10+.

For macOS development and DMG builds, see [MACOS.md](MACOS.md).

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements-build.txt
$env:PYTHONPATH='src'
.\.venv\Scripts\python -m pixelpipe.main
```

Run the automated checks:

```powershell
.\.venv\Scripts\python -m pytest -q
$env:PYTHONPATH='src'
.\.venv\Scripts\python tools\integration_check.py
```

Build the application folder:

```powershell
.\.venv\Scripts\pyinstaller PixelPipeEncoder.spec --noconfirm --clean
```

Compile `installer\PixelPipeEncoder.iss` with Inno Setup to produce the Windows
installer. See [PORTABLE.md](PORTABLE.md) for the portable package behavior.

## Contact

For questions, feedback, or collaboration, email
[mmahdighafoori10@gmail.com](mailto:mmahdighafoori10@gmail.com).

## Third-party components

PixelPipe uses PySide6/Qt and psutil and invokes FFmpeg as a separate program.
Applicable notices and licenses are included in `licenses/` and
`THIRD_PARTY_NOTICES.txt`.

The retro-platformer artwork is original PixelPipe artwork and does not include
Nintendo characters, logos, or game assets. See the [visual identity guide](DESIGN.md)
for the palette, pixel mark, type scale, and motion rules.
