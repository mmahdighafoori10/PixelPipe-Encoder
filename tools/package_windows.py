"""Package a tested PyInstaller folder as a portable ZIP and per-user installer."""
import argparse
import hashlib
import subprocess
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--iscc", type=Path, required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    bundle = args.bundle.resolve(strict=True)
    output = args.output.resolve()
    for path in ("PixelPipeEncoder.exe", "PixelPipeMCP.exe", "_internal/assets/splash.png"):
        if not (bundle / path).is_file():
            parser.error(f"Missing packaged component: {path}")
    output.mkdir(parents=True, exist_ok=True)
    import sys
    sys.path.insert(0, str(root / "src"))
    from pixelpipe import __version__

    stem = f"PixelPipe-Encoder-Portable-{__version__}"
    portable = output / f"{stem}.zip"
    setup = output / f"PixelPipe-Encoder-Setup-{__version__}.exe"
    subprocess.run([str(args.iscc.resolve()), "/Qp", f"/O{output}",
                    f"/DMyAppBuildDir={bundle}", str(root / "installer/PixelPipeEncoder.iss")],
                   check=True)
    with ZipFile(portable, "w", ZIP_DEFLATED, compresslevel=5) as archive:
        for path in sorted(bundle.rglob("*")):
            if path.is_file():
                archive.write(path, f"{stem}/{path.relative_to(bundle).as_posix()}")
        archive.write(root / "PORTABLE.md", f"{stem}/PORTABLE.md")
    with ZipFile(portable) as archive:
        if bad := archive.testzip():
            raise RuntimeError(f"ZIP verification failed for {bad}")
    checksums = []
    for path in (portable, setup):
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            while chunk := stream.read(1024 * 1024):
                digest.update(chunk)
        checksums.append(f"{digest.hexdigest()}  {path.name}")
    (output / f"PixelPipe-Encoder-v{__version__}-SHA256SUMS.txt").write_text(
        "\n".join(checksums) + "\n", encoding="ascii")


if __name__ == "__main__":
    main()
