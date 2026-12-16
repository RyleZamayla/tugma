"""Entry point for the packaged app (PyInstaller). Same as the `paluwagan` command."""
import os
import sys


def _unblock_windows_download():
    """Remove Windows' "downloaded from the internet" mark from the app's own DLLs.

    Explorer copies that mark (an NTFS stream named Zone.Identifier) onto every file it
    extracts from a downloaded zip, and .NET then refuses to load pythonnet's
    Python.Runtime.dll ("Failed to resolve Python.Runtime.Loader.Initialize"), so the
    window can't open. Only the app's own binaries are touched, never the workspace.
    """
    if os.name != "nt" or not getattr(sys, "frozen", False):
        return
    root = getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
    for folder, _dirs, files in os.walk(root):
        for name in files:
            if name.lower().endswith((".dll", ".pyd", ".exe")):
                try:
                    os.remove(os.path.join(folder, name) + ":Zone.Identifier")
                except OSError:
                    pass  # no mark (usual case), or not NTFS (e.g. exFAT USB stick)


if __name__ == "__main__":
    _unblock_windows_download()
    from paluwagan.cli import main

    sys.exit(main())
