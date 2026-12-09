"""Shared fixtures for Phase 5 end-to-end integration validation.

Provides a local HTTP media server that serves:
  * real MP4 / MKV media bytes (valid magic, > MIN_MEDIA_SIZE)
  * HTML content under a `.mp4`/`.mkv` name (HTML-as-media attack)
  * a JSON document
  * a tiny file (< MIN_MEDIA_SIZE)
  * a redirect-loop endpoint

This is the authorized local test infrastructure referenced by AGENTS.md §30/§5.
"""

import threading
import http.server
import socketserver
from pathlib import Path
import pytest


# --- payloads -------------------------------------------------------------

# Valid MP4 (ftyp box) padded to > 10KB so file validation passes.
MP4_MAGIC = b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom" + b"\x00" * 2048
MP4_PAYLOAD = MP4_MAGIC + b"A" * (20 * 1024)

# Valid MKV (EBML header) padded to > 10KB.
MKV_MAGIC = b"\x1a\x45\xdf\xa3\x01\x00\x00\x00"
MKV_PAYLOAD = MKV_MAGIC + b"B" * (20 * 1024)

HTML_BODY = (
    b"<!DOCTYPE html><html><head><title>Not a video</title></head>"
    b"<body><h1>Login to continue</h1><p>Human verification required.</p></body></html>"
)
JSON_BODY = b'{"error":"not found","message":"no media here"}'
TINY_BODY = b"tiny"

# Serve HTML under a .mp4 name to emulate an HTML file disguised as media.
HTML_AS_MP4 = HTML_BODY
HTML_AS_MKV = HTML_BODY


class _Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args, **kwargs):  # silence default logging
        pass

    def _send(self, body: bytes, content_type: str, code: int = 200):
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?", 1)[0].split("#", 1)[0]
        if path == "/sample.mp4":
            self._send(MP4_PAYLOAD, "video/mp4")
        elif path == "/sample.mkv":
            self._send(MKV_PAYLOAD, "video/x-matroska")
        elif path == "/fake.mp4":
            # attacker serves HTML with a media content-type and .mp4 name
            self._send(HTML_AS_MP4, "video/mp4")
        elif path == "/fake.mkv":
            self._send(HTML_AS_MKV, "video/x-matroska")
        elif path == "/fake.mp4.html":
            self._send(HTML_BODY, "text/html")
        elif path == "/sample.html.mp4":
            # attacker serves HTML under a .html.mp4 name -> INTERMEDIATE, never DIRECT_MEDIA
            self._send(HTML_BODY, "text/html")
        elif path == "/sample.html.mkv":
            self._send(HTML_BODY, "video/x-matroska")
        elif path == "/html_landing":
            self._send(HTML_BODY, "text/html")
        elif path == "/neutral_landing":
            self._send(
                b"<!DOCTYPE html><html><head><title>Movie Page</title></head>"
                b"<body><h1>Example Movie</h1><p>Stream below.</p></body></html>",
                "text/html",
            )
        elif path == "/verify_human":
            # explicit human-verification landing page
            self._send(
                b"<!DOCTYPE html><html><head><title>Verify</title></head>"
                b"<body><div class='cf-turnstile'>verify you are human</div></body></html>",
                "text/html",
            )
        elif path == "/data.json":
            self._send(JSON_BODY, "application/json")
        elif path == "/tiny.mp4":
            self._send(TINY_BODY, "video/mp4")
        elif path == "/loop1":
            self.send_response(302)
            self.send_header("Location", "/loop2")
            self.end_headers()
        elif path == "/loop2":
            self.send_response(302)
            self.send_header("Location", "/loop1")
            self.end_headers()
        else:
            self._send(b"not found", "text/html", code=404)


@pytest.fixture(scope="session")
def media_server():
    """Start an authorized local media server; yield its base URL."""
    with socketserver.TCPServer(("127.0.0.1", 0), _Handler) as httpd:
        port = httpd.server_address[1]
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{port}"
        yield base
        httpd.shutdown()
