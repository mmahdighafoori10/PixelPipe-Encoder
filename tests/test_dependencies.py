import hashlib
import io
from pathlib import Path
from threading import Event
from types import SimpleNamespace
import zipfile
from urllib.error import URLError

import pytest
import pixelpipe.dependencies as dependencies

from pixelpipe.dependencies import (
    DependencyError,
    InstallationCancelled,
    _raise_if_cancelled,
    _safe_extract_zip,
)


def test_safe_extract_zip_extracts_normal_members(tmp_path: Path) -> None:
    archive = tmp_path / "safe.zip"
    with zipfile.ZipFile(archive, "w") as package:
        package.writestr("ffmpeg/bin/ffmpeg.exe", b"test")

    destination = tmp_path / "out"
    _safe_extract_zip(archive, destination, Event())

    assert (destination / "ffmpeg" / "bin" / "ffmpeg.exe").read_bytes() == b"test"


@pytest.mark.parametrize("filename", ["../outside.exe", "C:/outside.exe", "bin/CON", "bin/file.exe:other"])
def test_safe_extract_zip_rejects_path_traversal(tmp_path: Path, filename: str) -> None:
    archive = tmp_path / "unsafe.zip"
    with zipfile.ZipFile(archive, "w") as package:
        package.writestr(filename, b"unsafe")

    with pytest.raises(DependencyError, match="unsafe path"):
        _safe_extract_zip(archive, tmp_path / "out", Event())

    assert not (tmp_path / "outside.exe").exists()


def test_cancelled_dependency_action_stops_immediately() -> None:
    cancel = Event()
    cancel.set()

    with pytest.raises(InstallationCancelled):
        _raise_if_cancelled(cancel)


def test_macos_install_does_not_download_windows_build(monkeypatch) -> None:
    expected = object()
    monkeypatch.setattr(dependencies, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(dependencies, "_install_macos_ffmpeg", lambda report, cancel: expected)
    monkeypatch.setattr(
        dependencies, "_download_checksum",
        lambda cancel: pytest.fail("macOS attempted to download a Windows build"),
    )
    assert dependencies.install_ffmpeg() is expected


def test_macos_missing_homebrew_provides_recovery_guide(monkeypatch) -> None:
    monkeypatch.setattr(dependencies, "find_homebrew", lambda: None)
    with pytest.raises(DependencyError, match="https://brew.sh/"):
        dependencies._install_macos_ffmpeg(lambda percent, message: None, Event())


def test_macos_finder_launch_checks_homebrew_without_path(monkeypatch, tmp_path: Path) -> None:
    expected = object()
    monkeypatch.setattr(dependencies, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(dependencies, "tools_directory", lambda: tmp_path / "tools")
    monkeypatch.setattr(dependencies, "resource_path", lambda path: tmp_path / path)
    monkeypatch.setattr(dependencies.shutil, "which", lambda executable: None)
    monkeypatch.setattr(
        dependencies, "validate_ffmpeg_directory",
        lambda directory, source: expected if directory == Path("/opt/homebrew/bin").resolve() else None,
    )
    assert dependencies.locate_ffmpeg() is expected


def test_unix_cached_installation_uses_names_without_exe(monkeypatch, tmp_path: Path) -> None:
    binary = tmp_path / "ffmpeg" / "versions" / "abc123" / "bin" / "ffmpeg"
    binary.parent.mkdir(parents=True)
    binary.touch()
    expected = object()
    monkeypatch.setattr(dependencies, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(dependencies, "os", SimpleNamespace(name="posix"))
    monkeypatch.setattr(dependencies, "tools_directory", lambda: tmp_path)
    monkeypatch.setattr(dependencies, "resource_path", lambda path: tmp_path / "missing" / path)
    monkeypatch.setattr(dependencies.shutil, "which", lambda executable: None)
    monkeypatch.setattr(
        dependencies, "validate_ffmpeg_directory",
        lambda directory, source: expected if directory == binary.parent else None,
    )
    assert dependencies.locate_ffmpeg() is expected


def _mock_windows_download(monkeypatch, tmp_path, *, valid_checksum=True):
    class Response(io.BytesIO):
        @property
        def headers(self):
            return {"Content-Length": str(len(self.getbuffer()))}

    content = io.BytesIO()
    with zipfile.ZipFile(content, "w") as archive:
        archive.writestr("build/bin/ffmpeg.exe", b"encoder")
        archive.writestr("build/bin/ffprobe.exe", b"probe")
        archive.writestr("build/LICENSE", b"fixture license")
    download = content.getvalue()
    checksum = hashlib.sha256(download).hexdigest() if valid_checksum else "0" * 64

    def download_response(request, timeout):
        if request.full_url == dependencies.FFMPEG_CHECKSUM_URL:
            return Response(f"{checksum}  ffmpeg-release-essentials.zip".encode())
        assert request.full_url == dependencies.FFMPEG_DOWNLOAD_URL
        return Response(download)

    monkeypatch.setattr(dependencies, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(dependencies, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(dependencies, "tools_directory", lambda: tmp_path)
    monkeypatch.setattr(dependencies.urllib.request, "urlopen", download_response)
    monkeypatch.setattr(dependencies, "_read_version", lambda exe: f"{exe.stem} version fixture")
    return checksum


def test_missing_windows_tools_install_after_checksum_and_probe(monkeypatch, tmp_path):
    checksum = _mock_windows_download(monkeypatch, tmp_path)
    messages = []
    installation = dependencies.install_ffmpeg(lambda value, text: messages.append((value, text)))
    assert installation.ffmpeg == tmp_path / "ffmpeg" / "versions" / checksum[:12] / "bin" / "ffmpeg.exe"
    assert installation.ffmpeg.read_bytes() == b"encoder"
    assert installation.ffprobe.read_bytes() == b"probe"
    assert (installation.ffmpeg.parent.parent / "licenses" / "LICENSE").is_file()
    assert messages[-1][0] == 100
    assert list((tmp_path / "ffmpeg").iterdir()) == [tmp_path / "ffmpeg" / "versions"]


def test_wrong_checksum_never_publishes_files(monkeypatch, tmp_path):
    _mock_windows_download(monkeypatch, tmp_path, valid_checksum=False)
    with pytest.raises(DependencyError, match="verification failed"):
        dependencies.install_ffmpeg()
    assert list((tmp_path / "ffmpeg").iterdir()) == []


def test_invalid_tools_preserve_existing_managed_version(monkeypatch, tmp_path):
    checksum = _mock_windows_download(monkeypatch, tmp_path)
    old_dir = tmp_path / "ffmpeg" / "versions" / checksum[:12]
    original = old_dir / "bin" / "ffmpeg.exe"
    original.parent.mkdir(parents=True)
    original.write_bytes(b"old version")
    monkeypatch.setattr(dependencies, "_read_version", lambda _: "invalid output")
    with pytest.raises(DependencyError, match="No files were installed"):
        dependencies.install_ffmpeg()
    assert original.read_bytes() == b"old version"
    assert list(old_dir.parent.iterdir()) == [old_dir]
    assert list(old_dir.parent.parent.iterdir()) == [old_dir.parent]


def test_install_cancelled_before_publish_leaves_no_managed_tools(monkeypatch, tmp_path):
    _mock_windows_download(monkeypatch, tmp_path)
    canceled = Event()

    def report(value, _message):
        if value == 95:
            canceled.set()

    with pytest.raises(InstallationCancelled):
        dependencies.install_ffmpeg(report, canceled)
    assert list((tmp_path / "ffmpeg").iterdir()) == []


def test_offline_windows_install_explains_checksum_failure(monkeypatch, tmp_path):
    _mock_windows_download(monkeypatch, tmp_path)

    def fail(_request, timeout):
        raise URLError("network unavailable")

    monkeypatch.setattr(dependencies.urllib.request, "urlopen", fail)
    with pytest.raises(DependencyError, match="Could not download the FFmpeg checksum: .*network unavailable"):
        dependencies.install_ffmpeg()
    assert list(tmp_path.iterdir()) == []
