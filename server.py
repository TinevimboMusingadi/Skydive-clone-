import json
import os
import queue
import threading
import uuid
from collections import deque
from concurrent.futures import Future
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import runner
import targets

STATIC = targets.ROOT / "static"
lock = threading.Lock()
jobs = queue.Queue()
active = {}
early_stops = deque(maxlen=64)
guard = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    def send(self, data, kind):
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/config":
            return self.send(
                json.dumps(
                    {
                        "tasks": targets.TASKS,
                        "live": bool(runner.KEY),
                        "desktop": targets.DESKTOP_SUPPORTED,
                    }
                ).encode(),
                "application/json",
            )
        if self.path in ("/", "/browser.png", "/desktop.png"):
            return self.send(
                (
                    STATIC / ("index.html" if self.path == "/" else self.path[1:])
                ).read_bytes(),
                "text/html; charset=utf-8" if self.path == "/" else "image/png",
            )
        self.send_error(404)

    def do_POST(self):
        if self.headers.get("X-Relay") != "1":
            return self.send_error(403)
        try:
            size = int(self.headers["Content-Length"])
            if not 0 < size < 1024:
                raise ValueError
            data = json.loads(self.rfile.read(size))
            token = str(uuid.UUID(data["token"]))
            if self.path == "/stop":
                with guard:
                    if token in active:
                        active[token].set()
                    else:
                        early_stops.append(token)
                return self.send(b"", "text/plain")
            env, mode = data["env"], data["mode"]
            task = targets.TASKS[data["task"]]
            threshold = float(data["threshold"])
            if (
                self.path != "/run"
                or env not in ("browser", "desktop")
                or (env == "desktop" and not targets.DESKTOP_SUPPORTED)
                or mode not in ("Hybrid", "Computer Use")
                or not 0.5 <= threshold <= 0.99
            ):
                raise ValueError
        except (TypeError, ValueError, KeyError, IndexError, AttributeError):
            return self.send_error(400)
        if not lock.acquire(False):
            return self.send_error(409)
        with guard:
            event = active[token] = threading.Event()
            if token in early_stops:
                event.set()

        def emit(obj):
            self.wfile.write(json.dumps(obj).encode() + b"\n")
            self.wfile.flush()

        try:
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson")
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()
            future = Future()
            jobs.put(
                (
                    future,
                    partial(runner.run, env, task, mode, threshold, emit, event.is_set),
                )
            )
            future.result()
        except ValueError as err:
            emit({"error": str(err)})
        except Exception:  # noqa: BLE001 - keep provider details private
            emit(
                {
                    "error": "Run interrupted. Check the display, Chromium and API connection."
                }
            )
        finally:
            with guard:
                active.pop(token, None)
            lock.release()


if __name__ == "__main__":
    # Loopback by default. Set RELAY_HOST=0.0.0.0 for private cloud previews.
    host = os.getenv("RELAY_HOST", "127.0.0.1")
    server = ThreadingHTTPServer((host, int(os.getenv("RELAY_PORT", "3000"))), Handler)
    print(f"Relay listening on http://{host}:{server.server_port}", flush=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    # Tk must create and destroy its windows on the same persistent thread.
    while True:
        future, job = jobs.get()
        try:
            future.set_result(job())
        except Exception as error:  # noqa: BLE001 - forward to request thread
            future.set_exception(error)
