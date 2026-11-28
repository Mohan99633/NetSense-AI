from datetime import UTC, datetime, timedelta
from time import monotonic, sleep
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app.alerts import AlertGate
from backend.app.main import create_app
from backend.app.storage import Store
from backend.app.testing import Checks
from backend.app.triage import compare, metric_deltas


def wait_for(client, path, predicate):
    deadline = monotonic() + 12
    while monotonic() < deadline:
        response = client.get(path)
        assert response.status_code == 200, response.text
        result = response.json()
        if predicate(result):
            return result
        sleep(0.15)
    raise AssertionError(f"{path} did not reach the expected state")


def test_guided_reuses_suite_and_saves_idempotent_verification(tmp_path):
    app = create_app(tmp_path, Checks(""))
    with TestClient(app, base_url="http://localhost") as client:
        wait_for(
            client, "/api/v1/network/metrics", lambda result: result["measurement"]
        )
        response = client.post("/api/v1/investigations", json={})
        assert response.status_code == 201
        path = "/api/v1/investigations/" + response.json()["id"]
        before = wait_for(client, path, lambda row: row["baseline_status"] != "RUNNING")
        assert len(before["baseline"]) == 6
        assert (
            client.post(
                path + "/verify", json={"action": "arbitrary command"}
            ).status_code
            == 422
        )
        # Route discovery can consume the cooldown before the baseline finishes.
        app.state.runtime.last_test = monotonic()
        assert (
            client.post(path + "/verify", json={"action": "repeat"}).status_code == 429
        )
        app.state.runtime.last_test = -100
        response = client.post(path + "/verify", json={"action": "repeat"})
        assert response.status_code == 202, response.text
        final = wait_for(client, path, lambda row: row["comparison"] is not None)
        assert final["action"] == "repeat"
        assert final["comparison"]["comparable_context"]
        assert any(
            row["outcome"] == "Inconclusive" for row in final["comparison"]["checks"]
        )
        assert (
            client.post(path + "/verify", json={"action": "reconnect"}).json()["action"]
            == "repeat"
        )
        assert len(client.get("/api/v1/tests/runs").json()) == 2
    with TestClient(app, base_url="http://localhost") as client:
        assert client.get(path).json()["comparison"] == final["comparison"]


def test_changed_context_is_inconclusive():
    assert metric_deltas(
        {"latency_ms": [30, 100, 10], "loss_percent": 20},
        {"latency_ms": [11, 14, 12], "loss_percent": 10},
    ) == {"median_latency_ms": -18, "loss_percent": -10}

    def run(context, status):
        return {
            "context": {"interface": context},
            "status": status,
            "results": [
                {
                    "check": "interface",
                    "status": status,
                    "result": {"up": status == "PASS"},
                }
            ],
        }

    assert (
        compare(run("eth0", "FAIL"), run("eth0", "PASS"))["checks"][0]["outcome"]
        == "Improved"
    )
    assert (
        compare(run("eth0", "FAIL"), run("eth1", "PASS"))["checks"][0]["outcome"]
        == "Inconclusive"
    )


def test_alert_requires_repeat_and_evidence_and_cools_down():
    gate = AlertGate()

    def update(at, *, evidence=True, flagged=True):
        return gate.update(at=at, interval=5, flagged=flagged, corroborated=evidence)

    assert not any(update(t, evidence=False) for t in range(0, 40, 5))
    assert not update(40)
    assert not update(45)
    assert update(50)
    assert gate.active
    assert not update(55)
    assert not update(60, flagged=False)
    assert not gate.active
    assert not any(update(t) for t in range(65, 100, 5))
    assert not update(360)
    assert not update(365)
    assert update(370)


def seed_metric(store, timestamp, **fields):
    with patch("backend.app.storage.now", return_value=timestamp.isoformat()):
        store.write(
            "metric",
            {
                "interface": "private-adapter",
                "connected": True,
                "gateway": "private.gateway",
                "latency_ms": 12,
                "dns_ms": 23,
                "interval_seconds": 5,
                "diagnostics": [],
                **fields,
            },
        )


def test_replay_boundary_events_and_redacted_export(tmp_path):
    base = datetime.now(UTC) - timedelta(minutes=5)
    store = Store(tmp_path)
    seed_metric(store, base, wifi={"bssid": "private-ap-a"})
    seed_metric(
        store,
        base + timedelta(seconds=5),
        wifi={"bssid": "private-ap-b"},
        connected=False,
    )
    seed_metric(store, base + timedelta(seconds=35), wifi={"bssid": "private-ap-b"})
    with patch(
        "backend.app.storage.now",
        return_value=(base + timedelta(seconds=10)).isoformat(),
    ):
        store.write(
            "test",
            {
                "status": "FAIL",
                "results": [
                    {
                        "check": "gateway",
                        "status": "FAIL",
                        "executed_at": (base + timedelta(seconds=9)).isoformat(),
                        "target": "private.gateway",
                    }
                ],
            },
        )
    store.close()
    with TestClient(
        create_app(tmp_path, Checks("")), base_url="http://localhost"
    ) as client:
        params = {
            "start": (base + timedelta(seconds=2)).isoformat(),
            "end": (base + timedelta(seconds=40)).isoformat(),
        }
        result = client.get("/api/v1/replay", params=params)
        assert result.status_code == 200
        assert len(result.json()["samples"]) == 2
        assert [event["category"] for event in result.json()["events"]] == [
            "link",
            "roam",
            "test",
            "gap",
            "link",
        ]
        assert [event["type"] for event in result.json()["events"]] == [
            "link_down",
            "access_point_changed",
            "test_result",
            "collection_resumed",
            "link_up",
        ]
        download = client.get("/api/v1/replay", params={**params, "download": True})
        assert "attachment" in download.headers["content-disposition"]
        assert download.json() == result.json()
        assert "private" not in download.text
        assert "Interface 1" in download.text


def test_sessions_label_without_overlap_and_evaluate_chronologically(tmp_path):
    base = datetime.now(UTC) - timedelta(minutes=45)
    store = Store(tmp_path)
    windows = []
    for index, (label, count) in enumerate(
        [("healthy", 65), ("healthy", 20), ("issue", 15)]
    ):
        start = base + timedelta(minutes=12 * index)
        end = start + timedelta(seconds=(count - 1) * 5)
        for i in range(count):
            seed_metric(
                store,
                start + timedelta(seconds=i * 5),
                latency_ms=240 if label == "issue" else 15 + i % 6,
                dns_ms=20 + i % 9,
            )
        windows.append(
            {
                "start": start.isoformat(),
                "end": end.isoformat(),
                "label": label,
                "scenario": "ethernet",
            }
        )
    store.close()
    with TestClient(
        create_app(tmp_path, Checks("")), base_url="http://localhost"
    ) as client:
        keys = []
        for window in windows:
            result = client.post("/api/v1/field-sessions", json=window)
            assert result.status_code == 201, result.text
            keys.append(result.json()["id"])
        assert client.post("/api/v1/field-sessions", json=windows[0]).status_code == 409
        score = client.post(
            "/api/v1/field-sessions/evaluate", json={"sessions": keys[::-1]}
        )
        assert score.status_code == 200, score.text
        assert score.json()["training_samples"] == 65
        assert score.json()["issue_sessions_total"] == 1
        assert score.json()["healthy_observed_hours"] > 0
        assert client.delete("/api/v1/field-sessions/" + keys[0]).status_code == 204
        assert len(client.get("/api/v1/field-sessions").json()) == 2
        assert client.get("/api/v1/system/readiness").json()["checks"]
