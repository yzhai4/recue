"""Launch an isolated llama-server per capacity. Only ever talk to loopback."""

import hashlib
import os
import platform
import re
import secrets
import socket
import subprocess
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from .client import Client, MODEL

WEIGHTS = "Qwen3-4B-Instruct-2507-Q4_K_M.gguf"
WEIGHT_HASH = "3605803b982cb64aead44f6c1b2ae36e3acdb41d8e46c8a94c6533bc4c67e597"
CACHE = Path.home() / ".cache" / "recue"
DEFAULT_SERVER = CACHE / "llama-b13797" / "llama-server"
DEFAULT_MODEL = CACHE / WEIGHTS
CONTEXT = 16384


def digest_file(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for part in iter(lambda: f.read(4 << 20), b""):
            h.update(part)
    return h.hexdigest()


def flags(slots):
    return ["--host", "127.0.0.1", "--offline", "--alias", MODEL,
            "--parallel", str(slots), "--ctx-size", str(CONTEXT*slots),
            "--no-kv-unified", "--cont-batching", "--no-cache-prompt", "--cache-ram", "0",
            "--flash-attn", "on", "--fit", "off", "--slots", "--no-ui",
            "--cors-origins", "localhost", "--no-cache-idle-slots",
            "--n-gpu-layers", "99", "--threads", "6", "--threads-batch", "6"]


def environment(binary, weights):
    if not binary.is_file() or not weights.is_file():
        raise FileNotFoundError("provide --server and --model (see notes/local.md)")
    sha = digest_file(weights)
    if sha != WEIGHT_HASH:
        raise ValueError("this comparison requires the pinned Qwen GGUF")
    version = subprocess.run([str(binary), "--version"], capture_output=True, check=True, text=True)
    build = re.search(r"version: (.+)", version.stderr + version.stdout)
    return dict(model=WEIGHTS, weights_sha256=sha, server_sha256=digest_file(binary),
                version=build[1] if build else "unknown", platform=platform.system(),
                os_version=platform.mac_ver()[0] or platform.release(),
                arch=platform.machine(), python=platform.python_version())


@contextmanager
def launch(binary, weights, slots, log):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    args = [str(binary), "-m", str(weights), "--port", str(port), *flags(slots)]
    env = {k: v for k, v in os.environ.items() if not k.startswith(("LLAMA_", "GGML_"))}
    env["LLAMA_API_KEY"] = secrets.token_hex(32)
    client = Client(port, env["LLAMA_API_KEY"])
    with log.open("xb") as f:
        proc = subprocess.Popen(args, stdout=f, stderr=subprocess.STDOUT, env=env)
        try:
            for _ in range(900):
                if proc.poll() is not None:
                    raise RuntimeError("llama-server stopped during startup, see " + str(log))
                try:
                    if client.get("/health", timeout=1).get("status") == "ok":
                        break
                except (OSError, RuntimeError):
                    pass
                time.sleep(.1)
            else:
                raise TimeoutError("llama-server startup")
            props = client.get("/props")
            if len(client.get("/slots")) != slots:
                raise RuntimeError("server capacity mismatch")
            ctx = props.get("default_generation_settings", {}).get("n_ctx")
            if ctx != CONTEXT:
                raise RuntimeError(f"server context per slot is {ctx}, expected {CONTEXT}")
            yield client
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=12)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()


class Sampler:
    """Measure server-side overlap separately from submitted HTTP work."""

    def __init__(self, client, slots):
        self.client = client
        self.slots = slots
        self.stop = threading.Event()
        self.errors = 0
        self.failure = None
        self.counts = [0] * (slots + 1)
        self.worker = threading.Thread(target=self.poll, daemon=True)

    def poll(self):
        while not self.stop.is_set():
            try:
                status = self.client.get("/slots", timeout=2)
                if not isinstance(status, list) or len(status) != self.slots:
                    raise ValueError("server slot drift")
                if any(type(slot["is_processing"]) is not bool for slot in status):
                    raise ValueError("invalid server occupancy")
                active = sum(slot["is_processing"] for slot in status)
                self.counts[active] += 1
            except OSError:
                self.errors += 1
            except Exception as exc:
                self.failure = exc
                return
            self.stop.wait(.025)

    def __enter__(self):
        self.worker.start()
        return self

    def __exit__(self, *args):
        self.stop.set()
        self.worker.join()
        if self.failure is not None:
            raise RuntimeError("server occupancy sampling failed") from self.failure
        if not args[0] and not sum(self.counts):
            raise RuntimeError("no server occupancy samples")
