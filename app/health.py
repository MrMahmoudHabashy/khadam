"""Minimal HTTP health endpoint.

Render (and most PaaS free tiers) require a web service to bind $PORT and
answer HTTP requests, otherwise the service is marked unhealthy and restarted.
The bot itself talks to Telegram over long polling, so this thread exists only
to keep the platform happy and to give uptime pings something to hit.
"""
from __future__ import annotations

import logging
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

log = logging.getLogger("app.health")

STARTED_AT = None


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        body = b'{"status":"ok"}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_HEAD(self):  # noqa: N802
        self.send_response(200)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, fmt, *args):
        # Keep platform health pings out of the normal log stream.
        return


def start_health_server(port: int) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer(("0.0.0.0", port), _Handler)
    thread = threading.Thread(target=server.serve_forever, name="health", daemon=True)
    thread.start()
    log.info("health server listening on 0.0.0.0:%s", port)
    return server
