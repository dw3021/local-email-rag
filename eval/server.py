"""Ephemeral loopback HTTP server shared by tests and benchmarks."""
from contextlib import contextmanager
import socket
from threading import Thread
import time

import httpx
import uvicorn


@contextmanager
def serve(app):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
        thread = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 10
            while not server.started:
                if not thread.is_alive() or time.monotonic() > deadline:
                    raise RuntimeError("Local test server failed to start")
                time.sleep(0.02)
            with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False,
                              timeout=600) as client:
                yield client
        finally:
            server.should_exit = True
            thread.join(timeout=10)
            assert not thread.is_alive()
