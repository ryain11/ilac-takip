"""Host detection, processes, downloads and archive extraction."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
from typing import Mapping, Sequence
import urllib.error
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parent.parent
MOBILE_DIR = ROOT / "mobile"
BUILD_DIR = ROOT / "build"
TOOLCHAIN_DIR = ROOT / ".toolchain"


class BuildError(Exception):
    """A build failure with a message meant for the user."""


@dataclass(frozen=True)
class Host:
    os: str  # "linux", "windows" or "mac"
    arch: str  # "x64" or "arm64"

    @property
    def windows(self) -> bool:
        return self.os == "windows"

    @classmethod
    def detect(cls) -> "Host":
        systems = {"Linux": "linux", "Windows": "windows", "Darwin": "mac"}
        machines = {"x86_64": "x64", "amd64": "x64", "arm64": "arm64", "aarch64": "arm64"}
        system = systems.get(platform.system())
        arch = machines.get(platform.machine().lower())
        if system is None or arch is None:
            raise BuildError(
                f"Unsupported host: {platform.system()} {platform.machine()}"
            )
        return cls(system, arch)


def log(message: str) -> None:
    print(f"[build] {message}", flush=True)


def warn(message: str) -> None:
    print(f"[build] WARNING: {message}", file=sys.stderr, flush=True)


def run(
    command: Sequence[str | Path],
    *,
    cwd: Path | None = None,
    env: Mapping[str, str] | None = None,
    input_text: str | None = None,
) -> None:
    args = [str(part) for part in command]
    log("$ " + " ".join(args))
    try:
        subprocess.run(args, cwd=cwd, env=env, input=input_text, text=True, check=True)
    except FileNotFoundError as exc:
        raise BuildError(f"Command not found: {args[0]}") from exc
    except subprocess.CalledProcessError as exc:
        raise BuildError(
            f"Command failed with exit code {exc.returncode}: {' '.join(args)}"
        ) from exc


def output_of(command: Sequence[str | Path]) -> str | None:
    """Return the combined output of a command, or None if it cannot run."""
    try:
        completed = subprocess.run(
            [str(part) for part in command],
            capture_output=True,
            text=True,
            timeout=60,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return (completed.stdout + completed.stderr).strip()


def _open(url: str):
    request = urllib.request.Request(url, headers={"User-Agent": "medassist-build"})
    return urllib.request.urlopen(request, timeout=60)


def fetch_bytes(url: str) -> bytes:
    try:
        with _open(url) as response:
            return response.read()
    except (urllib.error.URLError, OSError) as exc:
        raise BuildError(f"Could not fetch {url}: {exc}") from exc


def _digest(path: Path, algorithm: str) -> str:
    digest = hashlib.new(algorithm)
    with path.open("rb") as handle:
        while chunk := handle.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def download(url: str, name: str, *, checksum: str, algorithm: str) -> Path:
    """Download into the toolchain cache and verify the published checksum."""
    cache = TOOLCHAIN_DIR / "downloads"
    cache.mkdir(parents=True, exist_ok=True)
    target = cache / name
    if target.is_file() and _digest(target, algorithm) == checksum:
        return target
    log(f"Downloading {url}")
    partial = target.with_name(target.name + ".part")
    try:
        with _open(url) as response, partial.open("wb") as handle:
            shutil.copyfileobj(response, handle)
    except (urllib.error.URLError, OSError) as exc:
        raise BuildError(f"Download failed for {url}: {exc}") from exc
    if _digest(partial, algorithm) != checksum:
        partial.unlink()
        raise BuildError(f"Checksum mismatch for {url}; the file was discarded.")
    partial.replace(target)
    return target


def install_archive(archive: Path, destination: Path) -> None:
    """Extract an archive with a single top-level folder to ``destination``.

    Extraction happens in a temporary folder first, so an interrupted run never
    leaves a half-installed tool behind.
    """
    log(f"Extracting {archive.name}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as staging:
        if archive.name.endswith(".zip"):
            with zipfile.ZipFile(archive) as bundle:
                for info in bundle.infolist():
                    extracted = bundle.extract(info, staging)
                    # zipfile drops the executable bit on Unix.
                    if os.name != "nt" and (info.external_attr >> 16) & 0o111:
                        os.chmod(extracted, 0o755)
        else:
            with tarfile.open(archive) as bundle:
                if hasattr(tarfile, "data_filter"):
                    bundle.extractall(staging, filter="data")
                else:
                    bundle.extractall(staging)
        entries = list(Path(staging).iterdir())
        if len(entries) != 1 or not entries[0].is_dir():
            raise BuildError(f"Unexpected archive layout in {archive.name}")
        if destination.exists():
            shutil.rmtree(destination)
        entries[0].rename(destination)
