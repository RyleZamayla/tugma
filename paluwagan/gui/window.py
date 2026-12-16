"""Open Tugma (the Paluwagan reconciler) in its own window (pywebview: native WebKit on macOS)."""
from __future__ import annotations

import json
from pathlib import Path

from ..store import Workspace
from .api import Api

STATIC = Path(__file__).parent / "static"


def run_window(ws: Workspace, debug: bool = False) -> None:
    import webview
    from webview.dom import DOMEventHandler

    api = Api(ws)
    window = webview.create_window(
        "Tugma", url=str(STATIC / "index.html"), js_api=api,
        width=1320, height=860, min_size=(1040, 680), text_select=True,
        background_color="#f5f6f8",
    )
    api._window = window

    def on_drop(e):
        files = (e or {}).get("dataTransfer", {}).get("files", []) or []
        paths = [f.get("pywebviewFullPath") for f in files if f.get("pywebviewFullPath")]
        if paths:
            res = api.add_files(paths)
            window.evaluate_js(f"window.app && window.app.dropped({json.dumps(res)})")

    def bind():
        window.dom.document.events.dragover += DOMEventHandler(lambda e: None, True, True)
        window.dom.document.events.drop += DOMEventHandler(on_drop, True, True)

    window.events.loaded += bind
    webview.start(debug=debug, private_mode=True)
