"""A stand-in for Upstash's REST API that counts like Redis does."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def start(token: str = "t", port: int = 0) -> ThreadingHTTPServer:
    data: dict = {}
    lock = threading.Lock()

    def run(command):
        name, key, *rest = command
        if name == "INCR":
            data[key] = data.get(key, 0) + 1
            return data[key]
        if name == "HINCRBY":
            fields = data.setdefault(key, {})
            fields[rest[0]] = fields.get(rest[0], 0) + int(rest[1])
            return fields[rest[0]]
        if name == "GET":
            return str(data[key]) if key in data else None
        assert name == "EXPIRE", name
        return 1

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            commands = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            allowed = self.headers["Authorization"] == f"Bearer {token}"
            reply = {"error": "Unauthorized"}
            if allowed and self.path == "/multi-exec":
                with lock:
                    reply = [{"result": run(command)} for command in commands]
            body = json.dumps(reply).encode()
            self.send_response(200 if allowed else 401)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server
