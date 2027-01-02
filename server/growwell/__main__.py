"""Run a hub: `python -m growwell`."""
from __future__ import annotations

import asyncio
import contextlib
import logging
import signal
import sys

import uvicorn

from .app import create_app
from .config import Config
from .tls import lan_ips


class Server(uvicorn.Server):
    # Two servers share one process, so Ctrl+C is handled once, below.
    @contextlib.contextmanager
    def capture_signals(self):
        yield


async def serve(cfg: Config) -> None:
    app = create_app(cfg)
    common = dict(host="0.0.0.0", log_level="warning", ws_ping_interval=10, ws_ping_timeout=10, timeout_keep_alive=60)
    servers = [Server(uvicorn.Config(app, port=cfg.http_port, **common))]
    if cfg.role == "hub":
        certs = app.state.certs
        certs.ensure(lan_ips())
        secure = uvicorn.Config(app, port=cfg.https_port, lifespan="off", ssl_certfile=str(certs.cert), ssl_keyfile=str(certs.key), **common)
        secure.load()
        app.state.reload_tls = lambda: secure.ssl.load_cert_chain(str(certs.cert), str(certs.key))
        servers.append(Server(secure))

    def stop(*_):
        for s in servers:
            s.should_exit = True

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)

    print(f"\n  GrowWell {cfg.role} is running.\n")
    print(f"  Teacher, on this computer:  http://localhost:{cfg.http_port}")
    if cfg.role == "hub":
        for n, ip in enumerate(lan_ips()):
            print(f"  {'Students, on this network:' if n == 0 else 'If that does not open, try:'}  http://{ip}:{cfg.http_port}")
        print(f"  Once a phone is set up:     https://{cfg.hostname}.local:{cfg.https_port}")
    print("\n  Keep this window open. Press Ctrl+C to stop.\n", flush=True)
    await asyncio.gather(*(s.serve() for s in servers))


def main() -> None:
    # Lets the live connections get a word in while many requests are being worked on.
    sys.setswitchinterval(0.001)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    for noisy in ("httpx", "zeroconf"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    asyncio.run(serve(Config.from_env()))


if __name__ == "__main__":
    main()
