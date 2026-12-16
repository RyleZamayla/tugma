"""Entry point for the packaged app (PyInstaller). Same as the `paluwagan` command."""
import sys

from paluwagan.cli import main

if __name__ == "__main__":
    sys.exit(main())
