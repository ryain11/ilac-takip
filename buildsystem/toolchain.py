"""Build dependencies. Each tool reuses a suitable install or downloads one."""

from __future__ import annotations

from abc import ABC, abstractmethod
import json
import os
from pathlib import Path
import re
import shutil
import sys
import xml.etree.ElementTree as ElementTree

from .util import (
    TOOLCHAIN_DIR,
    BuildError,
    Host,
    download,
    fetch_bytes,
    install_archive,
    log,
    output_of,
    run,
)

NODE_DIST_URL = "https://nodejs.org/dist/latest-v24.x"
JDK_MAJOR = 17
JDK_API_URL = "https://api.adoptium.net/v3/assets/latest"
ANDROID_REPOSITORY_URL = "https://dl.google.com/android/repository"
# Pinned: newer command-line tools replace sdkmanager with a different CLI whose
# license handling does not work with the license-based Gradle auto-download.
CMDLINE_TOOLS_VERSION = "19.0"


def prepend_path(env: dict[str, str], directory: Path) -> None:
    # Windows environment names are case-insensitive but a dict is not.
    key = next((name for name in env if name.upper() == "PATH"), "PATH")
    env[key] = str(directory) + os.pathsep + env.get(key, "")


class Tool(ABC):
    name: str

    def __init__(self, host: Host) -> None:
        self.host = host

    @abstractmethod
    def ensure(self, env: dict[str, str]) -> None:
        """Make the tool available and describe it in ``env``."""


class NodeTool(Tool):
    name = "Node.js"

    def __init__(self, host: Host) -> None:
        super().__init__(host)
        self.node: Path | None = None
        self.npm: Path | None = None

    @staticmethod
    def _supported(node: str | Path) -> bool:
        """Match the Node.js range required by Expo SDK 58."""
        version = output_of([node, "-p", "process.versions.node"])
        match = re.fullmatch(r"(\d+)\.(\d+)\.\d+", version or "")
        if match is None:
            return False
        major, minor = int(match.group(1)), int(match.group(2))
        return (
            (major == 22 and minor >= 13)
            or (major == 24 and minor >= 3)
            or major >= 26
        )

    def _binaries(self, home: Path) -> tuple[Path, Path]:
        if self.host.windows:
            return home / "node.exe", home / "npm.cmd"
        return home / "bin" / "node", home / "bin" / "npm"

    def ensure(self, env: dict[str, str]) -> None:
        home = TOOLCHAIN_DIR / "node"
        node, npm = self._binaries(home)
        if not (npm.exists() and self._supported(node)):
            system_node, system_npm = shutil.which("node"), shutil.which("npm")
            if system_node and system_npm and self._supported(system_node):
                node, npm = Path(system_node), Path(system_npm)
            else:
                self._download(home)
                node, npm = self._binaries(home)
        self.node, self.npm = node, npm
        prepend_path(env, node.parent)
        log(f"Node.js: {node}")

    def _download(self, home: Path) -> None:
        system = {"linux": "linux", "mac": "darwin", "windows": "win"}[self.host.os]
        extension = "zip" if self.host.windows else "tar.gz"
        suffix = f"-{system}-{self.host.arch}.{extension}"
        sums = fetch_bytes(f"{NODE_DIST_URL}/SHASUMS256.txt").decode("utf-8")
        for line in sums.splitlines():
            checksum, _, name = line.partition("  ")
            if name.startswith("node-v") and name.endswith(suffix):
                archive = download(
                    f"{NODE_DIST_URL}/{name}",
                    name,
                    checksum=checksum,
                    algorithm="sha256",
                )
                install_archive(archive, home)
                return
        raise BuildError(f"No Node.js download found for {suffix}")


class JdkTool(Tool):
    name = f"JDK {JDK_MAJOR}"

    def _is_wanted(self, home: Path) -> bool:
        javac = home / "bin" / ("javac.exe" if self.host.windows else "javac")
        version = output_of([javac, "-version"]) or ""
        return re.search(rf"^javac {JDK_MAJOR}\b", version, re.MULTILINE) is not None

    def _local_home(self) -> Path:
        home = TOOLCHAIN_DIR / "jdk"
        return home / "Contents" / "Home" if self.host.os == "mac" else home

    def ensure(self, env: dict[str, str]) -> None:
        candidates = [self._local_home()]
        if env.get("JAVA_HOME"):
            candidates.insert(0, Path(env["JAVA_HOME"]))
        home = next((path for path in candidates if self._is_wanted(path)), None)
        if home is None:
            self._download()
            home = self._local_home()
        env["JAVA_HOME"] = str(home)
        prepend_path(env, home / "bin")
        log(f"JDK: {home}")

    def _download(self) -> None:
        architecture = "x64" if self.host.arch == "x64" else "aarch64"
        url = (
            f"{JDK_API_URL}/{JDK_MAJOR}/hotspot?architecture={architecture}"
            f"&image_type=jdk&os={self.host.os}&vendor=eclipse"
        )
        assets = json.loads(fetch_bytes(url))
        if not assets:
            raise BuildError(f"No JDK {JDK_MAJOR} download for this host: {url}")
        package = assets[0]["binary"]["package"]
        archive = download(
            package["link"],
            package["name"],
            checksum=package["checksum"],
            algorithm="sha256",
        )
        install_archive(archive, TOOLCHAIN_DIR / "jdk")


class AndroidSdkTool(Tool):
    """Android SDK. Requires ``JdkTool`` to have run first.

    Only the command-line tools and platform-tools are installed here. Gradle
    downloads the exact platform, build-tools, NDK and CMake versions the
    project asks for, once the SDK licenses are accepted.
    """

    name = "Android SDK"

    def __init__(self, host: Host, *, accept_licenses: bool) -> None:
        super().__init__(host)
        self.accept_licenses = accept_licenses

    @staticmethod
    def _license_file(sdk: Path) -> Path:
        return sdk / "licenses" / "android-sdk-license"

    def ensure(self, env: dict[str, str]) -> None:
        sdk = TOOLCHAIN_DIR / "android-sdk"
        existing = env.get("ANDROID_HOME")
        if existing and self._license_file(Path(existing)).is_file():
            sdk = Path(existing)
        env["ANDROID_HOME"] = str(sdk)
        env.pop("ANDROID_SDK_ROOT", None)

        tools = sdk / "cmdline-tools" / CMDLINE_TOOLS_VERSION
        sdkmanager = tools / "bin" / (
            "sdkmanager.bat" if self.host.windows else "sdkmanager"
        )
        if not sdkmanager.is_file():
            self._download_cmdline_tools(tools)
        command = [sdkmanager, f"--sdk_root={sdk}"]

        if not self._license_file(sdk).is_file():
            self._accept(command, env)
            if not self._license_file(sdk).is_file():
                raise BuildError("The Android SDK licenses were not accepted.")
        if not (sdk / "platform-tools").is_dir():
            run([*command, "platform-tools"], env=env)
        log(f"Android SDK: {sdk}")

    def _accept(self, command: list, env: dict[str, str]) -> None:
        if self.accept_licenses:
            run([*command, "--licenses"], env=env, input_text="y\n" * 100)
        elif sys.stdin.isatty():
            log("Review and accept the Android SDK licenses:")
            run([*command, "--licenses"], env=env)
        else:
            raise BuildError(
                "Android SDK licenses must be accepted. Run the build in a "
                "terminal, or pass --accept-licenses if you agree to them."
            )

    def _download_cmdline_tools(self, destination: Path) -> None:
        manifest = ElementTree.fromstring(
            fetch_bytes(f"{ANDROID_REPOSITORY_URL}/repository2-3.xml")
        )
        host_os = {"linux": "linux", "mac": "macosx", "windows": "windows"}[self.host.os]
        wanted = f"cmdline-tools;{CMDLINE_TOOLS_VERSION}"
        for package in manifest.iter("remotePackage"):
            if package.get("path") != wanted:
                continue
            for entry in package.iter("archive"):
                if entry.findtext("host-os") != host_os:
                    continue
                name = entry.findtext("complete/url")
                checksum = entry.findtext("complete/checksum")
                if name and checksum:
                    archive = download(
                        f"{ANDROID_REPOSITORY_URL}/{name}",
                        name,
                        checksum=checksum,
                        algorithm="sha1",
                    )
                    install_archive(archive, destination)
                    return
        raise BuildError(f"{wanted} was not found in the Android repository")
