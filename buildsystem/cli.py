"""Command line of the build system."""

from __future__ import annotations

import argparse
import os
from typing import Sequence

from .targets import GROUPS, TARGETS, Context
from .util import BuildError, Host, log, warn


def _parser() -> argparse.ArgumentParser:
    targets = "\n".join(
        f"  {name:<10}{target.description}" for name, target in TARGETS.items()
    )
    parser = argparse.ArgumentParser(
        prog="build.py",
        description="Install dependencies and build MedAssist into build/.",
        epilog=f"targets:\n{targets}\n  {'all':<10}database and android (default)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "target", nargs="?", default="all", choices=[*GROUPS, *TARGETS]
    )

    mobile = parser.add_argument_group("mobile app")
    mobile.add_argument(
        "--api-url",
        default=os.environ.get("EXPO_PUBLIC_API_URL"),
        help="API address baked into the app, e.g. http://192.168.1.20:8080",
    )
    mobile.add_argument(
        "--arch",
        default="arm64-v8a,armeabi-v7a",
        help="Android CPU types (default: %(default)s).",
    )
    mobile.add_argument("--aab", action="store_true", help="Build an AAB, not an APK.")
    mobile.add_argument(
        "--accept-licenses",
        action="store_true",
        help="Accept the Android SDK licenses without prompting.",
    )

    database = parser.add_argument_group("database")
    database.add_argument(
        "--no-seed", action="store_true", help="Do not add the synthetic sample data."
    )
    database.add_argument(
        "--fresh-db",
        action="store_true",
        help="Start a new database; the old one is renamed, not deleted.",
    )
    database.add_argument(
        "--skip-optional", action="store_true", help="Do not install Pillow and numpy."
    )
    database.add_argument(
        "--install-ocr",
        action="store_true",
        help="Install Tesseract with apt-get (uses sudo) or Homebrew.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = _parser()
    options = parser.parse_args(argv)
    if options.api_url and not options.api_url.startswith(("http://", "https://")):
        parser.error("--api-url must start with http:// or https://")

    try:
        context = Context(Host.detect(), options)
        selected = [TARGETS[name] for name in GROUPS.get(options.target, (options.target,))]
        for target in selected:
            target.check(context)
        for target in selected:
            log(f"=== {target.name}: {target.description} ===")
            artifact = target.build(context)
            log(f"{target.name} built: {artifact}")
    except (BuildError, OSError) as exc:
        warn(str(exc))
        return 1
    except KeyboardInterrupt:
        warn("Build interrupted.")
        return 130
    return 0
