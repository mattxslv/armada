#!/usr/bin/env python3
"""download_to must reject a body shorter than its Content-Length."""
import http.server
import io
import os
import sys
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "decky/shared/armada-apps/py_modules"))
os.environ["ARMADA_ALLOW_INSECURE_URLS"] = "1"
from armada_apps import installers  # noqa: E402

BODY = b"x" * 5000


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Length", str(len(BODY) * (20 if self.path == "/short" else 1)))
        self.end_headers()
        self.wfile.write(BODY)
        self.close_connection = True

    def log_message(self, *args):
        pass


class DownloadTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def fetch(self, path):
        out = io.BytesIO()
        installers.download_to(out, self.base + path, threading.Event(), lambda done, total: None)
        return out.getvalue()

    def test_complete_download_is_accepted(self):
        self.assertEqual(self.fetch("/full"), BODY)

    def test_truncated_download_is_rejected(self):
        with self.assertRaisesRegex(RuntimeError, "Download incomplete \\(5000 of 100000 bytes\\)"):
            self.fetch("/short")


if __name__ == "__main__":
    unittest.main()
