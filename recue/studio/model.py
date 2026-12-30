"""On-demand local inference. Only a server started by this object can be stopped."""

import atexit
import http.client
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import threading
import time
from urllib.parse import urlsplit

from ..live.client import Client, MODEL, SEED
from ..live.server import DEFAULT_MODEL, DEFAULT_SERVER, flags


class Model:
    """A bounded stream client with a private llama.cpp process or a loopback endpoint."""

    def __init__(self, slots=2, idle=60, *, server=None, model=None, base_url=None,
                 model_id=None, api_key=None):
        if slots not in (1, 2) or idle <= 0:
            raise ValueError("slots must be 1 or 2 and idle must be positive")
        self.slots = slots
        self.idle = idle
        self.server = Path(server or os.getenv("RECUE_SERVER") or DEFAULT_SERVER).expanduser()
        self.weights = Path(model or os.getenv("RECUE_MODEL") or DEFAULT_MODEL).expanduser()
        url = base_url or os.getenv("RECUE_BASE_URL")
        self.external = bool(url)
        self.host = "127.0.0.1"
        self.port = None
        self.path = "/v1/chat/completions"
        self.name = MODEL
        self.key = secrets.token_hex(32)
        if self.external:
            u = urlsplit(url)
            if (u.scheme != "http" or u.hostname not in {"127.0.0.1", "localhost", "::1"}
                    or u.username is not None or u.query or u.fragment or not u.port):
                raise ValueError("RECUE_BASE_URL must be a loopback HTTP endpoint with a port")
            self.host = "::1" if u.hostname == "::1" else "127.0.0.1"
            self.port = u.port
            self.path = (u.path.rstrip("/") or "/v1") + "/chat/completions"
            self.name = model_id or os.getenv("RECUE_MODEL_ID") or self.weights.stem
            self.key = api_key or os.getenv("RECUE_API_KEY", "")
        self._gate = threading.Condition()
        self._startup = threading.Lock()
        self._closed = threading.Event()
        self._active = 0
        self._proc = None
        self._timer = None
        self._ready = False
        atexit.register(self.close)

    def status(self):
        with self._gate:
            return dict(loaded=bool(self._ready and self._proc and self._proc.poll() is None),
                        active=self._active, slots=self.slots, idle=self.idle,
                        backend="openai-local" if self.external else "llama.cpp",
                        model=self.name if self.external else self.weights.stem)

    def _start(self, canceled):
        if self.external:
            return
        with self._startup:
            if canceled():
                return
            if self._proc and self._proc.poll() is None and self._ready:
                return
            if not self.server.is_file() or not self.weights.is_file():
                raise FileNotFoundError("请设置 RECUE_SERVER 和 RECUE_MODEL 指向 llama-server 与 GGUF 权重")
            with socket.socket() as sock:
                sock.bind((self.host, 0))
                self.port = sock.getsockname()[1]
            args = [str(self.server), "-m", str(self.weights), "--port", str(self.port),
                    *flags(self.slots)]
            env = {k: v for k, v in os.environ.items() if not k.startswith(("LLAMA_", "GGML_"))}
            env["LLAMA_API_KEY"] = self.key
            self._ready = False
            self._proc = subprocess.Popen(args, env=env, stdin=subprocess.DEVNULL,
                                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            client = Client(self.port, self.key)
            try:
                deadline = time.monotonic() + 90
                while time.monotonic() < deadline:
                    if canceled():
                        self._stop()
                        return
                    if self._proc.poll() is not None:
                        raise RuntimeError("llama-server 启动失败，请检查权重与运行版本")
                    try:
                        if client.get("/health", timeout=1).get("status") == "ok":
                            break
                    except (OSError, RuntimeError, http.client.HTTPException):
                        pass
                    time.sleep(.08)
                else:
                    raise TimeoutError("llama-server 启动超时")
                if len(client.get("/slots", timeout=3)) != self.slots:
                    raise RuntimeError("llama-server 并发数不符")
                self._ready = True
            except BaseException:
                self._stop()
                raise

    def _stop(self):
        self._ready = False
        if self._proc and self._proc.poll() is None:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=6)
            except subprocess.TimeoutExpired:
                self._proc.kill()
                self._proc.wait()
        self._proc = None

    def _expire(self):
        with self._gate:
            if threading.current_thread() is self._timer and not self._active:
                self._timer = None
                self._stop()

    def release(self):
        """Release idle managed weights. External endpoints are never controlled."""
        with self._gate:
            if self.external or self._active:
                return False
            if self._timer:
                self._timer.cancel()
                self._timer = None
            self._stop()
            return True

    def close(self):
        self._closed.set()
        with self._startup, self._gate:
            if self._timer:
                self._timer.cancel()
                self._timer = None
            self._stop()
            self._gate.notify_all()
        atexit.unregister(self.close)

    def generate(self, messages, *, on_text=None, cancel=None, max_tokens=512, schema=None):
        """Stream visible deltas. Latency includes lazy loading and any slot wait."""
        start = time.perf_counter()
        result = dict(text="", input=0, output=0, first_ms=None, ms=0.0,
                      canceled=False, missing=True)

        def canceled():
            return self._closed.is_set() or (cancel is not None and cancel.is_set())

        def elapsed():
            return (time.perf_counter() - start) * 1000

        with self._gate:
            while self._active >= self.slots and not canceled():
                self._gate.wait(.05)
            if canceled():
                result.update(ms=elapsed(), canceled=True, missing=False)
                return result
            if self._timer:
                self._timer.cancel()
                self._timer = None
            self._active += 1
        try:
            self._start(canceled)
            if canceled():
                result.update(canceled=True, missing=False)
            else:
                self._stream(messages, max_tokens, schema, canceled, elapsed, on_text, result)
            result["ms"] = elapsed()
            return result
        finally:
            with self._gate:
                self._active -= 1
                if self._active == 0 and self._ready and not self._closed.is_set():
                    self._timer = threading.Timer(self.idle, self._expire)
                    self._timer.daemon = True
                    self._timer.start()
                self._gate.notify_all()

    def _stream(self, messages, limit, schema, canceled, elapsed, on_text, result):
        body = dict(model=self.name, messages=messages, temperature=0, seed=SEED,
                    max_tokens=limit, stream=True, stream_options={"include_usage": True})
        if not self.external:
            body["cache_prompt"] = False
        if schema is not None:
            body["response_format"] = dict(type="json_schema",
                json_schema=dict(name="decision", strict=True, schema=schema))
        headers = {"Content-Type": "application/json"}
        if self.key:
            headers["Authorization"] = "Bearer " + self.key
        conn = http.client.HTTPConnection(self.host, self.port, timeout=120)
        finished = threading.Event()

        def interrupt(sock):
            # A disconnect also cancels a long prefill, before the first SSE line.
            while not finished.wait(.05):
                if canceled():
                    try:
                        sock.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
                    return

        try:
            conn.connect()
            threading.Thread(target=interrupt, args=(conn.sock,), daemon=True).start()
            conn.request("POST", self.path, json.dumps(body, ensure_ascii=False).encode(), headers)
            with conn.getresponse() as response:
                if response.status != 200:
                    raise RuntimeError(f"本机模型接口返回 HTTP {response.status}")
                for line in response:
                    if canceled():
                        break
                    if not line.startswith(b"data:"):
                        continue
                    part = line[5:].strip()
                    if part == b"[DONE]":
                        return
                    packet = json.loads(part)
                    if packet.get("error"):
                        raise RuntimeError("本机模型返回推理错误")
                    usage = packet.get("usage") or {}
                    p, c = usage.get("prompt_tokens"), usage.get("completion_tokens")
                    if (type(p) is int and p > 0 and type(c) is int and c >= 0
                            and usage.get("total_tokens", p + c) == p + c):
                        result.update(input=p, output=c, missing=False)
                    for choice in packet.get("choices", ()):
                        delta = (choice.get("delta") or {}).get("content") or ""
                        if not delta:
                            continue
                        if result["first_ms"] is None and delta.strip():
                            result["first_ms"] = elapsed()
                        result["text"] += delta
                        if on_text:
                            on_text(delta)
                if not canceled():
                    raise RuntimeError("本机模型流式响应提前中断")
        except (OSError, http.client.HTTPException, json.JSONDecodeError):
            if not canceled():
                raise
        finally:
            finished.set()
            result["canceled"] = canceled()
            conn.close()
