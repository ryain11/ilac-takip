"""Allow running the CLI with ``python3 -m medassist``."""

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
