"""Small concurrent HTTP API for the loopback-only balance experiment."""

import argparse
from functools import partial
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import time
from urllib.parse import parse_qs, urlsplit


class Handler(BaseHTTPRequestHandler):
    def __init__(self, *args, instance, **kwargs):
        self.instance = instance
        super().__init__(*args, **kwargs)

    def respond(self, status, body):
        encoded = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def do_GET(self):
        target = urlsplit(self.path)
        result = {"instance": self.instance}
        if target.path == "/health":
            result["ready"] = True
        elif target.path == "/api/slow":
            try:
                delay = float(parse_qs(target.query).get("delay", ["3"])[0])
                if not 0 <= delay <= 30:
                    raise ValueError
            except ValueError:
                self.respond(HTTPStatus.BAD_REQUEST, {"error": "delay must be 0–30 seconds"})
                return
            self.log_message("slow:start")
            time.sleep(delay)
        elif target.path != "/api/whoami":
            self.respond(HTTPStatus.NOT_FOUND, {"error": "unknown route"})
            return
        self.respond(HTTPStatus.OK, result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("instance", choices=("api1", "api2", "api3"))
    parser.add_argument("port", type=int)
    options = parser.parse_args()
    handler = partial(Handler, instance=options.instance)
    with ThreadingHTTPServer(("127.0.0.1", options.port), handler) as server:
        server.serve_forever()


if __name__ == "__main__":
    main()
