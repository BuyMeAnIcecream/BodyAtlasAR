"""Serve the page on this computer and to phones on the same Wi-Fi.

    python3 tools/serve.py [port]
"""
import sys
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


class Handler(SimpleHTTPRequestHandler):
    extensions_map = {**SimpleHTTPRequestHandler.extensions_map,
                      ".usdz": "model/vnd.usdz+zip", ".glb": "model/gltf-binary"}

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()


port = int(sys.argv[1]) if len(sys.argv) > 1 else 8766
root = Path(__file__).resolve().parent.parent
ThreadingHTTPServer(("", port), partial(Handler, directory=str(root))).serve_forever()
