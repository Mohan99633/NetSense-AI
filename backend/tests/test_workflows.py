import asyncio
import os
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread

import pytest
from fastapi.testclient import TestClient

from backend.app.main import create_app
from backend.app.testing import Checks


class FixtureHandler(BaseHTTPRequestHandler):
    def do_HEAD(self):
        self.send_response(204)
        self.end_headers()

    def do_GET(self):
        self.send_response(204)
        self.end_headers()


@pytest.fixture
def service():
    server = ThreadingHTTPServer(("127.0.0.1", 0), FixtureHandler)
    worker = Thread(target=server.serve_forever, daemon=True)
    worker.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()
    worker.join()


def test_real_loopback_suite_and_report(tmp_path, service):
    with TestClient(
        create_app(tmp_path, Checks(service)), base_url="http://localhost"
    ) as client:
        result = client.post(
            "/api/v1/tests/run", json={"checks": ["tcp", "http", "tls", "dns"]}
        )
        assert result.status_code == 202
        key = result.json()["id"]
        for _ in range(50):
            run = client.get(f"/api/v1/tests/runs/{key}").json()
            if run["status"] != "RUNNING":
                break
            time.sleep(0.04)
        assert run["status"] == "PASS"
        # Windows route discovery can take longer than the loopback suite.
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline:
            reading = client.get("/api/v1/network/metrics").json()["measurement"]
            if reading and reading.get("service"):
                break
            time.sleep(0.1)
        else:
            pytest.fail("The monitor did not record the loopback service response")
        assert reading["service"]["reachable"] is True
        assert reading["service"]["http_status"] == 204
        assert [row["status"] for row in run["results"]] == [
            "PASS",
            "PASS",
            "SKIPPED",
            "SKIPPED",
        ]
        assert run["results"][1]["result"]["status_code"] == 204
        assert float(run["results"][0]["result"]["connection_ms"]) >= 0
        for extension, content in (
            ("json", "application/json"),
            ("csv", "text/csv"),
            ("html", "text/html"),
        ):
            export = client.get(f"/api/v1/reports/{key}/{extension}")
            assert export.status_code == 200
            assert export.headers["content-type"].startswith(content)
            assert "attachment;" in export.headers["content-disposition"]
            assert "HTTP response" in export.text


def test_release_watch_recovers_exports_and_restores(tmp_path):
    from backend.app.storage import Store
    from scripts.backup import backup

    unavailable = Event()

    class WatchedService(FixtureHandler):
        def do_HEAD(self):
            self.send_response(503 if unavailable.is_set() else 204)
            self.end_headers()

    server = ThreadingHTTPServer(("127.0.0.1", 0), WatchedService)
    worker = Thread(target=server.serve_forever, daemon=True)
    worker.start()
    original = tmp_path / "original"
    restored = tmp_path / "restored"
    restored.mkdir()
    copy = restored / "netsense.sqlite3"
    try:
        checks = Checks(f"http://127.0.0.1:{server.server_port}/health")
        with TestClient(
            create_app(original, checks), base_url="http://localhost"
        ) as client:
            started = client.post(
                "/api/v1/tests/run",
                json={
                    "checks": ["service_watch"],
                    "watch_probes": 3,
                    "watch_interval_seconds": 2,
                },
            )
            assert started.status_code == 202
            path = "/api/v1/tests/runs/" + started.json()["id"]

            def wait_for_probe(number):
                for _ in range(150):
                    row = client.get(path).json()
                    current = row.get("current") or (row["results"] or [{}])[0]
                    if current.get("result", {}).get("observed") == number:
                        return row
                    time.sleep(0.05)
                pytest.fail(f"Probe {number} never appeared")

            wait_for_probe(1)
            unavailable.set()
            wait_for_probe(2)
            unavailable.clear()
            row = wait_for_probe(3)
            assert row["status"] == "FAIL"
            summary = row["results"][0]["result"]
            assert [entry["http_status"] for entry in summary["transitions"]] == [
                204,
                503,
                204,
            ]
            assert summary["outages"] == summary["recoveries"] == 1
            assert summary["last_recovery_seconds"] >= 2
            report = client.get("/api/v1/reports/" + row["id"] + "/json")
            assert report.json()["results"] == row["results"]
            backup(original / "netsense.sqlite3", copy)
    finally:
        server.shutdown()
        server.server_close()
        worker.join()

    copy_store = Store(restored)
    try:
        assert copy_store.get("test", row["id"])["results"] == row["results"]
        with copy_store.engine.connect() as connection:
            assert (
                connection.exec_driver_sql("PRAGMA integrity_check").scalar_one()
                == "ok"
            )
    finally:
        copy_store.close()
    with TestClient(
        create_app(restored, Checks("")), base_url="http://localhost"
    ) as restarted:
        assert restarted.get(path).json()["results"] == row["results"]


def test_restart_promotes_partial_watch_to_exportable_error(tmp_path):
    from backend.app.storage import Store

    store = Store(tmp_path)
    partial = {"check": "service_watch", "status": "RUNNING", "result": {"observed": 1}}
    run = store.write("test", {"status": "RUNNING", "results": [], "current": partial})
    store.close()
    with TestClient(
        create_app(tmp_path, Checks("")), base_url="http://localhost"
    ) as client:
        recovered = client.get(f"/api/v1/tests/runs/{run['id']}").json()
        assert "current" not in recovered and recovered["status"] == "ERROR"
        assert recovered["results"][0]["result"]["observed"] == 1
        assert recovered["results"][0]["status"] == "ERROR"


def test_api_cancellation(tmp_path, monkeypatch):
    async def slow(*_):
        await asyncio.sleep(60)

    checks = Checks("http://127.0.0.1:9000")
    monkeypatch.setattr(checks, "measure", slow)
    with TestClient(
        create_app(tmp_path, checks), base_url="http://localhost"
    ) as client:
        run = client.post("/api/v1/tests/run", json={"checks": ["tcp", "http"]}).json()
        assert (
            client.post("/api/v1/tests/run", json={"checks": ["tcp"]}).status_code
            == 409
        )
        row = client.post(f"/api/v1/tests/runs/{run['id']}/cancel", json={}).json()
        assert row["status"] == "CANCELLED"
        assert [item["status"] for item in row["results"]] == ["CANCELLED", "CANCELLED"]
        assert isinstance(row["duration_ms"], float)


@pytest.mark.skipif(
    not os.getenv("NETSENSE_LIVE_TEST"),
    reason="Requires opt-in and the machine's live interface",
)
def test_opt_in_live_adapter(tmp_path):
    with TestClient(create_app(tmp_path), base_url="http://localhost") as client:
        response = client.get("/api/v1/network/interfaces")
        assert response.status_code == 200
        assert any(item["addresses"] for item in response.json() if item["up"])


@pytest.mark.asyncio
async def test_gateway_outcomes_and_udp_parser(monkeypatch):
    from backend.app import network
    from backend.app.schemas import Settings

    async def routes():
        return {"gateway": "192.0.2.1", "interface": "test", "dns": []}

    monkeypatch.setattr(network.adapter, "routes", routes)
    replies = iter([(True, 10.0), (False, None), (True, 15.0), (None, None)])

    async def ping(*args):
        return next(replies)

    monkeypatch.setattr(network, "ping", ping)
    checks = Checks("")
    row = await checks.execute("reliability", Settings())
    assert row["status"] == "FAIL"
    assert row["result"]["loss_percent"] == 33.33
    assert row["result"]["jitter_ms"] == 5
    assert (await checks.execute("gateway", Settings()))["status"] == "UNSUPPORTED"

    monkeypatch.setattr(network.shutil, "which", lambda _: "/tools/iperf3")

    async def iperf(*args, **kwargs):
        assert args[2] == "127.0.0.1" and "-u" in args
        return '{"end":{"sum":{"bits_per_second":5000000,"jitter_ms":0.5,"lost_percent":2}}}'

    monkeypatch.setattr(network, "command", iperf)
    row = await checks.execute("udp_throughput", Settings())
    assert row["result"] == {
        "throughput_mbps": 5.0,
        "jitter_ms": 0.5,
        "lost_percent": 2,
    }
    assert row["status"] == "PASS"


def test_live_training_rehydrates_from_db(tmp_path, monkeypatch):
    from backend.app import network
    from backend.app.storage import Store

    async def routes():
        return {"gateway": None, "interface": "test", "dns": []}

    monkeypatch.setattr(network.adapter, "routes", routes)
    store = Store(tmp_path)
    store.write("settings", {"baseline_samples": 60}, key="settings")
    for i in range(70):
        store.write(
            "metric",
            {"interface": "test", "latency_ms": i % 7 + 10, "dns_ms": i % 11 + 30},
        )
    store.close()
    with TestClient(create_app(tmp_path), base_url="http://localhost") as client:
        trained = client.post("/api/v1/ml/train", json={})
        assert trained.status_code == 200, trained.text
        assert trained.json()["state"] == "Ready"
        version = trained.json()["version"]
    with TestClient(create_app(tmp_path), base_url="http://localhost") as client:
        restored = client.get("/api/v1/ml/status").json()
        assert restored["version"] == version


@pytest.mark.asyncio
async def test_ipv4_and_ipv6_protocol_checks(service):
    from backend.app.schemas import Settings

    checks = Checks(service)
    assert (await checks.execute("ipv4", Settings()))["status"] == "PASS"
    assert (await checks.execute("ipv6", Settings()))["status"] in (
        "SKIPPED",
        "UNSUPPORTED",
    )


def test_cached_channel_estimate(tmp_path, monkeypatch):
    from backend.app import network

    calls = []

    async def nearby():
        calls.append(1)
        return {
            "status": "available",
            "networks": [
                {"frequency_mhz": 2412, "channel": 1},
                {"frequency_mhz": 2437, "channel": 6},
                {"frequency_mhz": 5975, "channel": 5},
                {"frequency_mhz": None, "channel": None},
            ],
        }

    monkeypatch.setattr(network.adapter, "nearby", nearby)
    with TestClient(create_app(tmp_path), base_url="http://localhost") as client:
        result = client.get("/api/v1/wifi/channels").json()
        assert result["recommendation"]["candidates"] == [11]
        assert len(result["channels"]) == 3
        assert client.get("/api/v1/wifi/networks").is_success
        assert len(calls) == 1
