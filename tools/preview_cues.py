"""Export PixelPipe's actual milestone cues in sequence, without playing audio."""
import argparse
import io
import sys
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from pixelpipe.feedback import render_tone  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    target = parser.parse_args().output
    with target.open("xb") as stream, wave.open(stream, "wb") as track:
        for index, name in enumerate(("half", "file", "batch")):
            with wave.open(io.BytesIO(render_tone(name, 52)), "rb") as cue:
                if index == 0:
                    track.setparams(cue.getparams())
                else:
                    track.writeframes(bytes(cue.getframerate() * cue.getsampwidth() // 2))
                track.writeframes(cue.readframes(cue.getnframes()))
    with wave.open(str(target), "rb") as check:
        print(f"{target.name}: {check.getnframes() / check.getframerate():.2f}s PCM")


if __name__ == "__main__":
    main()
