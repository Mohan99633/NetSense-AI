from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app import analysis, network
from backend.app.main import create_app
from backend.app.schemas import DeviceRequest, SimulationRequest, service_url
from backend.app.simulation import simulate, simulate_devices
from backend.app.storage import Store


def test_wal_persists_and_sources_are_isolated(tmp_path: Path):
    store = Store(tmp_path)
    row = store.write("metric", {"latency_ms": 8})
    store.write("metric", {"latency_ms": 55}, source="simulated")
    store.write("settings", {"interval_seconds": 5}, key="settings")
    store.write("settings", {"interval_seconds": 10}, key="settings")
    store.close()
    store = Store(tmp_path)
    assert store.list("metric") == [row]
    assert store.list("metric", source="simulated")[0]["latency_ms"] == 55
    assert store.get("settings", "settings")["interval_seconds"] == 10
    with store.engine.connect() as connection:
        assert connection.exec_driver_sql("PRAGMA journal_mode").scalar_one() == "wal"
    store.close()


def test_rates_with_reset_and_interface_change():
    counters = {"bytes_recv": 125000, "bytes_sent": 12500}
    prior = ("eth0", 4, {"bytes_recv": 0, "bytes_sent": 25000})
    assert network.rates(prior, ("eth0", 5, counters)) == {
        "download_mbps": 1.0,
        "upload_mbps": None,
    }
    assert network.rates(prior, ("eth1", 5, counters)) == {
        "download_mbps": None,
        "upload_mbps": None,
    }


@pytest.mark.parametrize(
    ("frequency", "expected"),
    [(2484, 14), (2412, 1), (5180, 36), (5955, 1), (None, None)],
)
def test_channels(frequency, expected):
    assert network.channel(frequency) == expected


@pytest.mark.asyncio
async def test_linux_link_parser(monkeypatch, tmp_path):
    (tmp_path / "wlan0" / "wireless").mkdir(parents=True)
    monkeypatch.setattr(network, "Path", lambda _: tmp_path)
    monkeypatch.setattr(network.shutil, "which", lambda _: "/usr/bin/iw")

    async def link(*args):
        assert args == ("iw", "dev", "wlan0", "link")
        return "Connected to 00:aa:bb:cc:dd:ee (on wlan0)\n SSID: A: B\n freq: 5180\n signal: -62 dBm\n tx bitrate: 180 MBit/s\n"

    monkeypatch.setattr(network, "command", link)
    result = await network.Linux().wifi()
    assert result["ssid"] == "A: B"
    assert result["channel"] == 36
    assert result["signal_dbm"] == -62


@pytest.mark.asyncio
async def test_windows_link_and_unsupported(monkeypatch):
    async def link(*args):
        return "    Name : Wi-Fi\n    SSID : Lab\n    AP BSSID : a0:12:34:56:78:90\n    Signal : 90%\n    Channel : 149\n    Radio type : 802.11ax\n"

    monkeypatch.setattr(network, "command", link)
    result = await network.Windows().wifi()
    assert result["signal_percent"] == 90
    assert result["bssid"] == "a0:12:34:56:78:90"
    assert (await network.Windows().nearby())["status"] == "unavailable"
    assert (await network.Generic().wifi())["status"] == "unsupported"


def test_scoring_stats_and_evidence():
    row = {
        "latency_ms": 220,
        "loss_percent": 6,
        "stability_percent": 85,
        "signal_dbm": -77,
    }
    health = analysis.health(row)
    assert health["coverage"] == 80
    assert 0 < health["score"] < 75
    assert analysis.health({"signal_dbm": -60, "dns_ms": 30})["score"] is None
    history = [{"latency_ms": 20} for _ in range(20)]
    assert analysis.deviations({"latency_ms": 23}, history) == []
    anomalies = analysis.deviations(row, history)
    assert anomalies[0]["median"] == 20
    findings = analysis.diagnostics(
        row, {"latency_limit_ms": 120, "dns_limit_ms": 250}, anomalies
    )
    assert {item["code"] for item in findings} >= {
        "latency_ms",
        "loss_percent",
        "signal_dbm",
        "baseline-latency_ms",
    }
    assert all(
        item["evidence"] and item["verification"] and item["alternatives"]
        for item in findings
    )


def test_live_model_warmup_and_inference():
    model = analysis.Model()
    assert model.infer({}) is None
    with pytest.raises(ValueError, match="60"):
        model.fit([{"latency_ms": 10}] * 5, 60)
    with pytest.raises(ValueError, match="vary"):
        model.fit([{"latency_ms": 7, "dns_ms": 8}] * 100, 60)
    model.fit(
        [{"latency_ms": 17 + k % 7, "dns_ms": 10 + k % 13} for k in range(100)],
        60,
        "eth0",
    )
    assert model.samples == 100
    assert model.infer({"latency_ms": 20, "dns_ms": 11, "interface": "eth1"}) is None
    assert (
        model.infer({"latency_ms": 1000, "dns_ms": 800, "interface": "eth0"})["version"]
        == model.version
    )


def test_synthetic_evaluation():
    report = analysis.evaluate()
    assert report["source"] == "simulated"
    assert (
        sum(sum(row) for row in report["confusion_matrix"])
        == report["evaluation_samples"]
        == 150
    )
    assert all(
        0 <= report[key] <= 1
        for key in ("precision", "recall", "f1", "false_positive_rate")
    )


def test_simulation_delivery_accounting_and_replay():
    config = SimulationRequest(seed=2, interruption=True, dns_failure=True)
    normal = simulate(config, normal=True)
    degraded = simulate(config)
    assert degraded == simulate(config)
    assert (
        degraded["sent"]
        == degraded["received"] + degraded["dropped"] + degraded["in_flight"]
    )
    assert degraded["metrics"]["latency_ms"] > normal["metrics"]["latency_ms"]
    assert degraded["metrics"]["loss_percent"] > normal["metrics"]["loss_percent"]
    assert degraded["metrics"]["dns_success"] is False


def test_device_recovery_and_heartbeat():
    config = DeviceRequest(count=1, ticks=16)
    [device] = simulate_devices(config)
    assert device["events"][5]["state"] == "RECOVERING"
    assert device["events"][6]["state"] == "DISCONNECTED"
    assert device["events"][8]["state"] == "CONNECTED"
    assert device["heartbeat_tick"] > 8
    assert [device] == simulate_devices(config)


@pytest.mark.parametrize(
    "url",
    [
        "file:///tmp/example",
        "https://a:b@example.org",
        "https://example.org:99999",
        "https://example.org/?token=x",
    ],
)
def test_endpoint_configuration_rejects_unsafe_urls(url):
    with pytest.raises(ValueError):
        service_url(url)


def test_api_security_settings_and_isolation(tmp_path):
    with TestClient(create_app(tmp_path), base_url="http://localhost") as client:
        prefix = "/api/v1"
        assert client.get(prefix + "/health").json()["storage"] == "SQLite WAL"
        assert (
            client.get(
                prefix + "/health", headers={"Host": "external.test"}
            ).status_code
            == 400
        )
        assert (
            client.patch(
                prefix + "/settings",
                json={"interval_seconds": 2},
                headers={"Origin": "https://external.test"},
            ).status_code
            == 403
        )
        assert client.post(prefix + "/tests/run", content="x").status_code == 415
        assert (
            client.post(
                prefix + "/assistant/chat", json={"question": "x" * 17000}
            ).status_code
            == 413
        )
        assert (
            client.post(
                prefix + "/tests/run",
                json={"checks": ["tcp"], "target": "external.test"},
            ).status_code
            == 422
        )
        assert (
            client.patch(
                prefix + "/settings", json={"retention_days": None}
            ).status_code
            == 422
        )
        assert (
            client.patch(prefix + "/settings", json={"interval_seconds": 2}).json()[
                "interval_seconds"
            ]
            == 2
        )
        result = client.post(prefix + "/simulations", json={"seed": 4}).json()
        assert result["source"] == "simulated"
        assert (
            client.get(prefix + "/simulations/" + result["id"]).json()["id"]
            == result["id"]
        )
        assert all(
            row["source"] == "live"
            for row in client.get(prefix + "/network/history").json()
        )
        with client.websocket_connect("ws://localhost/ws/v1/metrics") as socket:
            message = socket.receive_json()
            assert message["measurement"]["source"] == "live"
        assert client.get(prefix + "/network/history?bucket_seconds=60").json()[0][
            "historical"
        ]
        assert client.post(
            prefix + "/assistant/chat", json={"question": "What is my packet loss?"}
        ).json()["references"]


def test_model_snapshot_restores_same_scores():
    rows = [{"latency_ms": 10 + i % 3, "dns_ms": 12 + i % 7} for i in range(80)]
    candidate = analysis.Model()
    candidate.fit(rows, 60, "eth0")
    snapshot = candidate.snapshot(rows, 60)
    restored = analysis.Model.restore(snapshot)
    row = {"latency_ms": 90, "dns_ms": 23, "interface": "eth0"}
    assert restored.infer(row) == candidate.infer(row)
    with pytest.raises(ValueError, match="incompatible"):
        analysis.Model.restore({**snapshot, "format": -1})


def test_backup_reads_committed_wal(tmp_path):
    from sqlite3 import connect
    from scripts.backup import backup

    store = Store(tmp_path)
    item = store.write("metric", {"latency_ms": 22})
    destination = tmp_path / "copy.sqlite3"
    backup(store.path, destination)
    with connect(destination) as copy:
        rows = copy.execute("SELECT id FROM records").fetchall()
        assert rows == [(item["id"],)]
    store.close()


def test_external_consent_and_read_endpoints(tmp_path, monkeypatch):
    monkeypatch.delenv("NETSENSE_GEMINI_API_KEY", raising=False)
    with TestClient(create_app(tmp_path), base_url="http://localhost") as client:
        for path in (
            "system/capabilities",
            "wifi/networks",
            "wifi/channels",
            "diagnostics",
            "anomalies",
            "ml/status",
            "tests",
            "tests/runs",
            "simulations",
            "devices",
            "reports",
            "settings",
        ):
            assert client.get(f"/api/v1/{path}").is_success
        assert client.get("/api/v1/simulations/unknown").status_code == 404
        assert (
            client.post("/api/v1/devices", json={"count": 1}).json()[0]["source"]
            == "simulated"
        )
        assert len(client.get("/api/v1/devices").json()) == 1
        response = client.post(
            "/api/v1/assistant/chat",
            json={"question": "latency?", "provider": "gemini"},
        )
        assert response.status_code == 403
        response = client.post(
            "/api/v1/assistant/chat",
            json={
                "question": "latency?",
                "provider": "gemini",
                "external_consent": True,
            },
        )
        assert response.status_code == 503


def test_diagnoses_correlate_service_and_recent_tls_evidence():
    from backend.app.storage import now

    run = {
        "id": "run-1",
        "results": [{"failure_code": "certificate_verification", "executed_at": now()}],
    }
    row = {
        "service": {"reachable": False},
        "gateway_reachable": True,
        "model": {
            "score": -0.05,
            "anomaly": True,
            "alert_active": True,
            "version": "unit-model",
        },
    }
    findings = analysis.diagnostics(
        row, {"latency_limit_ms": 120, "dns_limit_ms": 250}, [], run
    )
    assert {item["code"] for item in findings} == {"service-path", "tls", "ml-baseline"}


def test_health_weight_configuration(tmp_path):
    row = {"latency_ms": 250, "loss_percent": 0, "stability_percent": 100}
    weights = {
        "latency_ms": 5,
        "loss_percent": 40,
        "stability_percent": 20,
        "dns_ms": 10,
        "signal_dbm": 15,
        "throughput_mbps": 10,
    }
    assert analysis.health(row, weights)["score"] > analysis.health(row)["score"]
    with TestClient(create_app(tmp_path), base_url="http://localhost") as client:
        valid = client.patch("/api/v1/settings", json={"health_weights": weights})
        assert valid.status_code == 200
        assert valid.json()["health_weights"] == weights
        invalid = client.patch(
            "/api/v1/settings", json={"health_weights": {**weights, "latency_ms": 6}}
        )
        assert invalid.status_code == 422
        assert client.get("/api/v1/settings").json()["health_weights"] == weights
