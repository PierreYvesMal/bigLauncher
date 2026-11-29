#!/usr/bin/env python3
"""Serve the local kiosk interface and its display-content API."""

import argparse
import json
import logging
import os
import threading
import time
from datetime import datetime, timezone
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
import gpiod
from gpiod.line import Bias, Direction, Value

ROOT = Path(__file__).resolve().parent
GPIO_BUTTON_LINE = 23


class GpioButtonMonitor:
    def __init__(self):
        self._press_count = 0
        self._lock = threading.Lock()
        self._ready = threading.Event()
        self._stop = threading.Event()
        self._error = None
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self):
        self._thread.start()
        if not self._ready.wait(timeout=5):
            raise RuntimeError("Timed out while opening the GPIO button.")
        if self._error is not None:
            raise RuntimeError("Could not start the GPIO button monitor.") from self._error

    def stop(self):
        self._stop.set()
        self._thread.join()

    def press_count(self):
        with self._lock:
            return self._press_count

    def _run(self):
        try:
            with gpiod.request_lines(
                "/dev/gpiochip0",
                consumer="big-launcher",
                config={
                    GPIO_BUTTON_LINE: gpiod.LineSettings(
                        direction=Direction.INPUT,
                        bias=Bias.PULL_UP,
                    )
                },
            ) as request:
                previous_pressed = request.get_value(GPIO_BUTTON_LINE) == Value.INACTIVE
                last_press = 0.0
                self._ready.set()

                while not self._stop.wait(0.01):
                    pressed = request.get_value(GPIO_BUTTON_LINE) == Value.INACTIVE
                    if pressed and not previous_pressed:
                        now = time.monotonic()
                        if now - last_press >= 0.05:
                            with self._lock:
                                self._press_count += 1
                            last_press = now
                    previous_pressed = pressed
        except Exception as error:
            self._error = error
            self._ready.set()
            if not self._stop.is_set():
                logging.exception("GPIO button monitor stopped unexpectedly")


button_monitor = GpioButtonMonitor()

# Resolve these once, while main.py runs on the app's main thread. Calling
# autoclass() from the HTTP handler's Python thread makes JNI's FindClass use
# the system classloader, which cannot see org.kivy.android.PythonActivity.
# PythonActivity = autoclass('org.kivy.android.PythonActivity')
# Intent = autoclass('android.content.Intent')

class KioskHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/api/display":
            payload = {
                "title": os.environ.get("KIOSK_DISPLAY_TITLE", "A little moment of calm"),
                "message": os.environ.get(
                    "KIOSK_DISPLAY_MESSAGE",
                    "Take a breath, get comfortable, and enjoy your day.",
                ),
                "updated_at": datetime.now(timezone.utc).isoformat(),
            }
            body = json.dumps(payload).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return

        if path == "/healthz":
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"ok")
            return

        if path == "/api/button":
            payload = {"press_count": button_monitor.press_count()}
            body = json.dumps(payload).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return

        super().do_GET()

    def end_headers(self):
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
        self.send_header("Pragma", "no-cache")
        self.send_header("Expires", "0")
        super().end_headers()

def main():
    parser = argparse.ArgumentParser(description="Run the tablet kiosk app.")
    parser.add_argument("--host", default="127.0.0.1", help="Interface to bind to.")
    parser.add_argument("--port", type=int, default=8001, help="Port to listen on.")
    args = parser.parse_args()

    server = ThreadingHTTPServer((args.host, args.port), KioskHandler)
    try:
        button_monitor.start()
        print(f"Kiosk ready at http://{args.host}:{args.port}")
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping kiosk server.")
    finally:
        server.server_close()
        button_monitor.stop()


if __name__ == "__main__":
    main()

__version__ = "1.0.3"