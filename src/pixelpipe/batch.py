"""Queue selection, file history and a stable snapshot of an encoding run."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from time import monotonic

from .models import Container, EncodeJob, EncodeSettings, JobStatus


def size_text(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return f"{value:.0f} {unit}" if unit in {"B", "KB"} else f"{value:.1f} {unit}"
        value /= 1024
    return f"{size} B"


def file_size(path: Path | None) -> int:
    try:
        return path.stat().st_size if path else 0
    except OSError:
        return 0


def previous_output(source: Path, folder: Path | None, container: Container = Container.MP4) -> Path | None:
    for suffix in ("_encoded", "_compress", "_compressed", "_hq"):
        candidate = (folder or source.parent) / f"{source.stem}{suffix}.{container.value}"
        if candidate != source and candidate.is_file() and file_size(candidate):
            return candidate
    return None


def row_numbers(expression: str, count: int) -> set[int]:
    rows = set()
    for part in expression.lower().replace("،", ",").replace("–", "-").split(","):
        token = part.strip()
        if token in {"first", "last"}:
            token = "1" if token == "first" else str(count)
        first, _, last = token.partition("-")
        lo, hi = int(first), int(last) if "-" in token else int(first)
        lo, hi = sorted((lo, hi))
        if not 1 <= lo <= hi <= count:
            raise ValueError("Invalid row range")
        rows.update(range(lo - 1, hi))
    return rows


def matches_scope(job: EncodeJob, mode: str, existing: bool, selected: bool) -> bool:
    if not job.metadata or job.status in {JobStatus.ENCODING, JobStatus.VERIFYING}:
        return False
    if mode == "previous":
        return existing and not job.archived_source and job.source.is_file()
    if job.status == JobStatus.DONE:
        return False
    if mode == "new":
        return not existing and job.status == JobStatus.PENDING
    if mode == "retry":
        return job.status in {JobStatus.FAILED, JobStatus.SKIPPED, JobStatus.CANCELLED, JobStatus.KEPT}
    if mode == "selected":
        return selected
    if mode.startswith("ext:"):
        return job.source.suffix.casefold() in mode[4:].split(",")
    return mode == "all"


@dataclass(frozen=True)
class ArchiveEntry:
    source: Path
    output: Path
    source_stat: tuple
    output_stat: tuple

    @staticmethod
    def signature(path: Path) -> tuple:
        stat = path.stat()
        return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns

    def safe_to_recycle(self) -> bool:
        try:
            return (self.source.parent.name == "old_files"
                    and self.source.is_file() and not self.source.is_symlink()
                    and self.output.is_file() and not self.output.is_symlink()
                    and self.signature(self.source) == self.source_stat
                    and self.signature(self.output) == self.output_stat)
        except OSError:
            return False


class RunReport:
    def __init__(self, jobs: list[EncodeJob], settings: EncodeSettings):
        self.started = monotonic()
        self.date = datetime.now()
        self.jobs = jobs
        self.settings = settings
        self.sizes = {job.source: file_size(job.source) for job in jobs}
        self.archives: list[ArchiveEntry] = []
        self.folders: list[Path] = []
        self.text = ""
        self.summary = ""
        self.path: Path | None = None

    def finish(self) -> None:
        elapsed = max(0, round(monotonic() - self.started))
        plan = self.settings
        details = []
        original_bytes = output_bytes = 0
        for number, job in enumerate(self.jobs, 1):
            original = self.sizes[job.source]
            details.append(f"{number}. {job.status.value}   {job.source}")
            details.append(f"   {size_text(original)}   {job.encoder_used}   {job.message}")
            if job.plan_note:
                details.append(f"   {job.plan_note} · attempts: {job.attempts}")
            if job.status != JobStatus.DONE or not job.output:
                continue
            final = file_size(job.output)
            if final:
                output_bytes += final
                original_bytes += original
                if job.output.parent not in self.folders:
                    self.folders.append(job.output.parent)
                delta = f"{(final / original - 1):+.1%}" if original else "unknown"
                details.append(f"   {size_text(final)} ({delta})   {job.output}")
            else:
                details.append(f"   Output unavailable: {job.output}")
            if job.archived_source:
                details.append(f"   Archived: {job.archived_source}")
                if final:
                    try:
                        self.archives.append(ArchiveEntry(
                            job.archived_source, job.output, ArchiveEntry.signature(job.archived_source),
                            ArchiveEntry.signature(job.output)))
                    except OSError:
                        pass
        counts = "   ".join(
            f"{count} {status.value.lower()}" for status in JobStatus
            if (count := sum(job.status == status for job in self.jobs))
        )
        self.summary = counts + f"   ·   {elapsed // 60}m {elapsed % 60:02}s"
        if original_bytes:
            self.summary += (f"   ·   {size_text(original_bytes)} → {size_text(output_bytes)}"
                             f"  ({output_bytes / original_bytes - 1:+.1%})")
        self.text = "\n".join([
            "PixelPipe Encoder   /   " + self.date.strftime("%Y-%m-%d %H:%M:%S"),
            self.summary, "",
            f"{'Classic 10.5' if plan.classic else 'Standard'}   ·   {plan.resolution.value}   ·   "
            f"{plan.frame_rate or 'source'} fps   ·   {plan.quality.value}   ·   audio {plan.audio.value}",
            f"{plan.container.value.upper()} / {'copy picture' if plan.copy_video else plan.codec.value}"
            f"   ·   Size guard: {'on' if plan.never_increase else 'off'}"
            + (f"   ·   Target: {plan.target_reduction}% smaller" if plan.target_reduction else ""),
            "", *details,
        ])

    def save(self, folder: Path) -> None:
        path = folder / self.date.strftime("compression_report_%Y%m%d_%H%M%S_%f.txt")
        with path.open("x", encoding="utf-8") as stream:
            stream.write(self.text + "\n")
        self.path = path
