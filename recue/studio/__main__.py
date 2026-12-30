"""Local browser app and versioned Python package entry point."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import signal
import threading
from urllib.parse import urlsplit
import webbrowser

from .engine import Studio
from .streams import sample

ROOT = Path(__file__).resolve().parent
STATIC = {"/": ("web/index.html", "text/html; charset=utf-8"),
          "/app.js": ("web/app.js", "text/javascript; charset=utf-8"),
          "/style.css": ("web/style.css", "text/css; charset=utf-8"),
          "/sample.wav": ("sample.wav", "audio/wav")}


def act(app, req):
    kind = req["type"]
    if kind == "chat":
        return app.chat(req["text"])
    if kind == "stop":
        return app.stop()
    if kind == "release":
        return app.release()
    if kind == "signal":
        return app.signal(req["source"], req["text"], req.get("urgent", False), req.get("key") or "")
    if kind == "play":
        return app.play(req["scenario"])
    if kind == "pause":
        return app.pause()
    if kind == "sample":
        return app.signal(**sample(req["source"]))
    if kind == "digest":
        return app.digest()
    if kind == "retract":
        return app.retract(req["id"])
    raise ValueError("此操作不可用")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, value, status=200, mime="application/json; charset=utf-8"):
        raw = value if isinstance(value, bytes) else json.dumps(value, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'; object-src 'none'")
        self.end_headers()
        try:
            self.wfile.write(raw)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def allowed(self):
        return self.headers.get("Host") == self.server.host and self.headers.get(
            "Sec-Fetch-Site", "none") in ("none", "same-origin")

    def do_GET(self):
        if not self.allowed() and not (self.path == "/" and self.headers.get("Host") == self.server.host):
            return self.reply(dict(error="请使用本机入口"), 403)
        path = urlsplit(self.path).path
        if path in STATIC:
            name, mime = STATIC[path]
            return self.reply((ROOT / name).read_bytes(), mime=mime)
        if path == "/api/state":
            return self.reply(self.server.studio.state())
        if path == "/health":
            return self.reply(dict(app="ReCue", version="1.0.0", ready=True))
        if path == "/favicon.ico":
            return self.reply(b"", 204)
        return self.reply(dict(error="页面不存在"), 404)

    def do_POST(self):
        if (self.path != "/api/action" or not self.allowed() or
                self.headers.get("Origin") != "http://" + self.server.host or
                self.headers.get_content_type() != "application/json"):
            return self.reply(dict(error="仅接受来自本机工作台的操作"), 403)
        try:
            length = int(self.headers.get("Content-Length", 0))
            if not 0 < length <= 32768:
                raise ValueError("请求长度超限")
            value = act(self.server.studio, json.loads(self.rfile.read(length)))
            return self.reply(dict(ok=True, result=value))
        except (TypeError, KeyError, ValueError, RuntimeError) as exc:
            return self.reply(dict(error=str(exc)[:160] or "输入无效"), 400)


def main():
    parser = argparse.ArgumentParser(description="ReCue · 本机工作台")
    parser.add_argument("--home", type=Path, default=Path.home()/".local"/"share"/"recue")
    parser.add_argument("--port", type=int, default=28520)
    parser.add_argument("--slots", type=int, choices=[1, 2], default=2)
    parser.add_argument("--idle", type=int, default=60)
    parser.add_argument("--open", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as http:
        http.host = "127.0.0.1:" + str(http.server_port)
        http.studio = Studio(args.home, slots=args.slots, idle=args.idle)
        signal.signal(signal.SIGTERM, lambda *_: threading.Thread(target=http.shutdown).start())
        url = "http://" + http.host + "/"
        print("ReCue 1.0  " + url, flush=True)
        try:
            if args.open:
                webbrowser.open(url)
            http.serve_forever(.15)
        except KeyboardInterrupt:
            pass
        finally:
            http.studio.close()


if __name__ == "__main__":
    main()
