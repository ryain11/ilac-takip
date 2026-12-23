"""Build targets. Add a ``Target`` subclass and register it in ``TARGETS``."""

from __future__ import annotations

from abc import ABC, abstractmethod
import argparse
from datetime import datetime
import os
from pathlib import Path
import shutil
import sys

from .toolchain import AndroidSdkTool, JdkTool, NodeTool
from .util import (
    BUILD_DIR,
    MOBILE_DIR,
    ROOT,
    TOOLCHAIN_DIR,
    BuildError,
    Host,
    log,
    output_of,
    run,
    warn,
)

SERVE_SCRIPT = '''#!/usr/bin/env python3
"""Run the MedAssist API with this build's database and dependencies."""

from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE / "vendor")]

from medassist.cli import main

sys.exit(main(["--db", str(HERE / "medassist.db"), "serve", *sys.argv[1:]]))
'''


class Context:
    """Options and state shared by the targets of one build run."""

    def __init__(self, host: Host, options: argparse.Namespace) -> None:
        self.host = host
        self.options = options
        self.env = dict(os.environ)
        self.node = NodeTool(host)
        self._mobile_ready = False

    def install_mobile_dependencies(self) -> None:
        if self._mobile_ready:
            return
        self.node.ensure(self.env)
        run(
            [self.node.npm, "ci", "--include=dev", "--no-audit", "--no-fund"],
            cwd=MOBILE_DIR,
            env=self.env,
        )
        self._mobile_ready = True

    def bundle_env(self) -> dict[str, str]:
        env = dict(self.env)
        env.update(CI="1", EXPO_NO_TELEMETRY="1", NODE_ENV="production")
        if self.options.api_url:
            env["EXPO_PUBLIC_API_URL"] = self.options.api_url
        return env

    def expo(self, *arguments: str) -> None:
        cli = MOBILE_DIR / "node_modules" / "expo" / "bin" / "cli"
        run([self.node.node, cli, *arguments], cwd=MOBILE_DIR, env=self.bundle_env())


class Target(ABC):
    name: str
    description: str

    def check(self, context: Context) -> None:
        """Fail early, before anything is downloaded."""

    @abstractmethod
    def build(self, context: Context) -> Path:
        """Build the target and return the produced artifact."""


class DatabaseTarget(Target):
    name = "database"
    description = "SQLite database and the API server that serves it"

    def build(self, context: Context) -> Path:
        options = context.options
        output = BUILD_DIR / "database"
        output.mkdir(parents=True, exist_ok=True)

        package = output / "medassist"
        if package.exists():
            shutil.rmtree(package)
        shutil.copytree(
            ROOT / "medassist",
            package,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )

        database = output / "medassist.db"
        if options.fresh_db and database.exists():
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
            backup = database.with_name(f"medassist.db.bak-{stamp}")
            database.rename(backup)
            log(f"Previous database kept as {backup}")

        command = [sys.executable, "-m", "medassist", "--db", database, "init-db"]
        if not options.no_seed:
            command.append("--seed")
        run(command, cwd=output, env={**context.env, "PYTHONDONTWRITEBYTECODE": "1"})

        if not options.skip_optional:
            self._install_image_libraries(output / "vendor")
        self._check_ocr(context)
        (output / "serve.py").write_text(SERVE_SCRIPT, encoding="utf-8")
        return output

    @staticmethod
    def _install_image_libraries(vendor: Path) -> None:
        """Pillow and numpy enable the image quality gate before OCR."""
        if output_of([sys.executable, "-m", "pip", "--version"]) is None:
            raise BuildError(
                "pip is not available. Install it (Debian/Ubuntu: python3-pip) "
                "or pass --skip-optional to build without image quality checks."
            )
        if vendor.exists():
            shutil.rmtree(vendor)
        run([sys.executable, "-m", "pip", "install", "--target", vendor, "Pillow", "numpy"])

    def _check_ocr(self, context: Context) -> None:
        if self._ocr_ready():
            return
        if context.options.install_ocr:
            self._install_ocr(context.host)
            if not self._ocr_ready():
                raise BuildError("Tesseract with Turkish data is still not available.")
        else:
            warn(
                "Tesseract with Turkish data was not found, so the server cannot "
                "read camera photos (barcode and typed text still work). "
                "Re-run with --install-ocr or install it manually."
            )

    @staticmethod
    def _ocr_ready() -> bool:
        tesseract = shutil.which("tesseract")
        if tesseract is None:
            return False
        languages = (output_of([tesseract, "--list-langs"]) or "").split()
        return "tur" in languages and "eng" in languages

    @staticmethod
    def _install_ocr(host: Host) -> None:
        if host.os == "linux" and shutil.which("apt-get"):
            prefix = [] if os.geteuid() == 0 else ["sudo"]
            run([*prefix, "apt-get", "update"])
            run(
                [
                    *prefix, "apt-get", "install", "-y",
                    "tesseract-ocr", "tesseract-ocr-tur", "tesseract-ocr-eng",
                ]
            )
        elif host.os == "mac" and shutil.which("brew"):
            run(["brew", "install", "tesseract", "tesseract-lang"])
        else:
            raise BuildError(
                "Automatic Tesseract install supports apt-get and Homebrew only. "
                "Install it with the Turkish language data and add it to PATH."
            )


class AndroidTarget(Target):
    name = "android"
    description = "Android release APK (or AAB with --aab)"

    def check(self, context: Context) -> None:
        host = context.host
        if host.arch != "x64" and host.os != "mac":
            raise BuildError(
                "Google's Android build tools need an x86_64 Linux or Windows "
                "computer, or macOS."
            )

    def build(self, context: Context) -> Path:
        options = context.options
        if not options.api_url:
            warn(
                "No --api-url given. The app will only reach a server from the "
                "Android emulator; a real phone will show demo data."
            )
        context.install_mobile_dependencies()
        JdkTool(context.host).ensure(context.env)
        AndroidSdkTool(context.host, accept_licenses=options.accept_licenses).ensure(
            context.env
        )
        self._generate_native_project(context)
        return self._assemble(context)

    @staticmethod
    def _generate_native_project(context: Context) -> None:
        # prebuild rewrites the npm scripts in package.json; keep ours.
        manifest = MOBILE_DIR / "package.json"
        original = manifest.read_bytes()
        try:
            context.expo("prebuild", "--platform", "android", "--clean", "--no-install")
        finally:
            manifest.write_bytes(original)

    @staticmethod
    def _assemble(context: Context) -> Path:
        options = context.options
        android = MOBILE_DIR / "android"
        if context.host.windows:
            gradlew = android / "gradlew.bat"
        else:
            gradlew = android / "gradlew"
            gradlew.chmod(0o755)
        env = context.bundle_env()
        env.setdefault("GRADLE_USER_HOME", str(TOOLCHAIN_DIR / "gradle"))
        run(
            [
                gradlew,
                "bundleRelease" if options.aab else "assembleRelease",
                "--no-daemon",
                f"-PreactNativeArchitectures={options.arch}",
            ],
            cwd=android,
            env=env,
        )
        kind, extension = ("bundle", "aab") if options.aab else ("apk", "apk")
        built = (
            android / "app" / "build" / "outputs" / kind / "release"
            / f"app-release.{extension}"
        )
        if not built.is_file():
            raise BuildError(f"Gradle finished but {built} is missing")
        artifact = BUILD_DIR / "mobile" / "android" / f"medassist.{extension}"
        artifact.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(built, artifact)
        warn(
            "This build is signed with the public debug key: fine for testing on "
            "your own phone, not for publishing."
        )
        return artifact


class WebTarget(Target):
    name = "web"
    description = "Static web export of the mobile app"

    def build(self, context: Context) -> Path:
        context.install_mobile_dependencies()
        exported = MOBILE_DIR / "dist"
        context.expo("export", "--platform", "web", "--clear", "--output-dir", "dist")
        artifact = BUILD_DIR / "mobile" / "web"
        if artifact.exists():
            shutil.rmtree(artifact)
        shutil.copytree(exported, artifact)
        return artifact


TARGETS: dict[str, Target] = {
    target.name: target for target in (DatabaseTarget(), AndroidTarget(), WebTarget())
}
GROUPS = {"all": ("database", "android")}
