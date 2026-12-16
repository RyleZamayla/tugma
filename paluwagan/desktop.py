"""Small desktop actions that differ between macOS, Windows and Linux.

open_path   – open a file in its usual app (PDF viewer, Excel/Numbers) or a folder in Finder/Explorer
copy_text   – put text on the clipboard
app_home    – where the app keeps its workspace when run as a packaged (portable) app
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

IS_MAC = sys.platform == "darwin"
IS_WIN = sys.platform.startswith("win")


def open_path(p: str | Path) -> bool:
    p = str(p)
    if not os.path.exists(p):
        return False
    try:
        if IS_WIN:
            os.startfile(p)  # noqa: S606 – opens with the user's default app
        elif IS_MAC:
            subprocess.Popen(["open", p])
        else:
            subprocess.Popen(["xdg-open", p])
        return True
    except OSError:
        return False


def copy_text(text: str) -> bool:
    try:
        if IS_MAC:
            subprocess.run(["pbcopy"], input=text.encode("utf-8"), check=False)
            return True
        if IS_WIN:
            return _win_copy(text)
        for cmd in (["wl-copy"], ["xclip", "-selection", "clipboard"]):
            try:
                subprocess.run(cmd, input=text.encode("utf-8"), check=False)
                return True
            except FileNotFoundError:
                continue
    except OSError:
        pass
    return False


def _win_copy(text: str) -> bool:
    """Unicode text to the Windows clipboard (clip.exe would mangle ñ and –)."""
    import ctypes
    from ctypes import wintypes
    k32, u32 = ctypes.windll.kernel32, ctypes.windll.user32
    k32.GlobalAlloc.restype = wintypes.HGLOBAL
    k32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    k32.GlobalLock.restype = wintypes.LPVOID
    k32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    k32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    u32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    u32.SetClipboardData.restype = wintypes.HANDLE
    data = (text + "\0").encode("utf-16-le")
    if not u32.OpenClipboard(None):
        return False
    try:
        u32.EmptyClipboard()
        h = k32.GlobalAlloc(0x0002, len(data))          # GMEM_MOVEABLE
        ptr = k32.GlobalLock(h)
        ctypes.memmove(ptr, data, len(data))
        k32.GlobalUnlock(h)
        return bool(u32.SetClipboardData(13, h))        # CF_UNICODETEXT
    finally:
        u32.CloseClipboard()


def is_packaged() -> bool:
    return bool(getattr(sys, "frozen", False))


HOME_NOTE = ""   # set by app_home() when the data couldn't be kept next to the app


def app_home() -> Path:
    """Portable: a `workspace` folder next to the app, so the app and its data travel together.
    On a USB stick with both the Mac app and the Windows app side by side, they share it.
    If that folder can't be written (Program Files, a read-only or NTFS drive on a Mac), or macOS
    runs a downloaded copy from a hidden location ("App Translocation"), fall back to
    Documents/Tugma and explain why in HOME_NOTE."""
    global HOME_NOTE
    exe = Path(sys.executable).resolve()
    # macOS .app bundle: put it beside the bundle, not inside Contents/MacOS
    base = next((p.parent for p in exe.parents if p.suffix == ".app"), exe.parent)
    beside = base / "workspace"
    docs = Path.home() / "Documents"
    # data kept there before the app was renamed to Tugma stays where it is
    fallback = (docs / "Paluwagan Reconciler" / "workspace") if (docs / "Paluwagan Reconciler" / "workspace").is_dir() \
        else docs / "Tugma" / "workspace"
    translocated = "/AppTranslocation/" in str(exe)
    cands = [fallback] if translocated else [beside, fallback]
    for cand in cands:
        try:
            (cand / "statements").mkdir(parents=True, exist_ok=True)
            probe = cand / ".write-test"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
            if cand == fallback and translocated:
                HOME_NOTE = ("macOS is running this app from a hidden temporary copy (it was downloaded, "
                             f"so macOS quarantines it). Your data is kept in {fallback.parent} "
                             "instead of next to the app. To keep it next to the app (e.g. on a USB stick), "
                             "see 'Mac: the app opens but uses Documents' in READ ME FIRST.txt.")
            elif cand == fallback:
                HOME_NOTE = (f"The folder next to the app can't be written to ({beside.parent}), so your data "
                             f"is kept in {fallback.parent}. On a Mac, a USB stick formatted as "
                             "NTFS is read-only: use one formatted as exFAT.")
            return cand
        except OSError:
            continue
    return Path.cwd() / "workspace"
