from __future__ import annotations

import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ALLOWED_PATHS = frozenset(
    {
        "/api/chat",
        "/api/generate",
        "/api/tags",
        "/api/show",
        "/api/ps",
    }
)
UPSTREAM = os.getenv(
    "OLLAMA_UPSTREAM_URL",
    "http://host.docker.internal:11434",
).rstrip("/")


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self._proxy(read_body=False)

    def do_POST(self) -> None:
        self._proxy(read_body=True)

    def do_PUT(self) -> None:
        self.send_error(405)

    def do_DELETE(self) -> None:
        self.send_error(405)

    def log_message(self, format: str, *args: object) -> None:
        return

    def _proxy(self, *, read_body: bool) -> None:
        if self.path not in ALLOWED_PATHS:
            self.send_error(403)
            return
        body = None
        if read_body:
            length = int(self.headers.get("Content-Length", "0"))
            if length > 1_048_576:
                self.send_error(413)
                return
            body = self.rfile.read(length)
        request = Request(
            UPSTREAM + self.path,
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST" if read_body else "GET",
        )
        try:
            with urlopen(request, timeout=120) as response:
                payload = response.read()
                status = response.status
                content_type = response.headers.get("Content-Type", "application/json")
        except HTTPError as error:
            payload = error.read()
            status = error.code
            content_type = "application/json"
        except URLError:
            payload = json.dumps({"error": "Ollama upstream unavailable"}).encode()
            status = 502
            content_type = "application/json"
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


ThreadingHTTPServer(("0.0.0.0", 11434), Handler).serve_forever()
