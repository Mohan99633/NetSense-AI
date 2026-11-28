"""Exercise the live collector against a bounded, locally controlled HTTP service."""

import asyncio
import json
import platform
import socket
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

from backend.app import field, network
from backend.app.runtime import Runtime
from backend.app.storage import Store
from backend.app.testing import Checks


async def measure(directory: Path) -> dict:
    interface = next(
        row["name"] for row in network.interfaces() if row["type"] == "loopback"
    )
    available = True

    async def respond(reader, writer):
        try:
            await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 2)
            status = b"204 No Content" if available else b"503 Service Unavailable"
            writer.write(
                b"HTTP/1.1 "
                + status
                + b"\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
            )
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    server = await asyncio.start_server(respond, "127.0.0.1", 0, family=socket.AF_INET)
    port = server.sockets[0].getsockname()[1]
    store = Store(directory)
    url = f"http://127.0.0.1:{port}/health"
    runtime = Runtime(store, Checks(url))
    runtime.settings.interface = interface
    runtime.settings.interval_seconds = 2
    observations: dict[str, list[dict]] = {}
    sessions = []
    status_counts: dict[int, int] = {}
    started = monotonic()
    try:
        async with server:
            for name, label, count in (
                ("baseline", "healthy", 64),
                ("healthy", "healthy", 18),
                ("outage", "issue", 18),
                ("recovery", "healthy", 18),
            ):
                available = label == "healthy"
                rows = []
                for index in range(count):
                    # Independent application check and small variable loopback workload.
                    for _ in range(1 + index % 3):
                        code, _duration = await network.http_probe(url, method="HEAD")
                        if code != (204 if available else 503):
                            raise RuntimeError(
                                "Controlled HTTP status did not match the configured phase"
                            )
                        status_counts[code] = status_counts.get(code, 0) + 1
                    rows.append(await runtime.sample())
                    await asyncio.sleep(2)
                observations[name] = rows
                sessions.append(
                    {
                        "id": name,
                        "start": rows[0]["timestamp"],
                        "label": label,
                        "interface": interface,
                    }
                )
        retained = store.list("metric", limit=1500)
        if len(retained) != sum(len(rows) for rows in observations.values()):
            raise RuntimeError("Persistent sample count mismatch")
        return {
            "environment": platform.system(),
            "scope": "Controlled HTTP service failure and recovery on real loopback sockets",
            "elapsed_seconds": round(monotonic() - started, 2),
            "samples_persisted": len(retained),
            "independent_http_observations": status_counts,
            "evaluation": field.evaluate_sessions(sessions, observations),
        }
    finally:
        store.close()


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        print(json.dumps(asyncio.run(measure(Path(directory))), indent=2))
