import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest

from backend.app.storage import Store
from backend.app.triage import replay
from scripts.backup import backup
from scripts.soak_report import build_report, utc_time

START = datetime(2026, 1, 1, tzinfo=UTC)


def at(seconds: int) -> datetime:
    return START + timedelta(seconds=seconds)


def probe(seconds: int, status: int | None) -> dict:
    return {
        "observed_at": at(seconds).isoformat(),
        "http_status": status,
        "reachable": status is not None,
        "target": "private.endpoint",
    }


def test_soak_report_from_standalone_backup(tmp_path: Path):
    store = Store(tmp_path)
    records = (
        (0, probe(0, 204)),
        (10, probe(10, 503)),
        (20, probe(10, 503)),
        (30, probe(30, 204)),
        (50, probe(50, 204)),
        (60, probe(60, 503)),
        (90, probe(90, 204)),
        (100, probe(100, None)),
        (120, probe(120, 204)),
    )
    for offset, service in records:
        with patch("backend.app.storage.now", return_value=at(offset).isoformat()):
            store.write("metric", {"interface": "private-device", "service": service})
    for offset, source, historical in [(80, "simulated", False), (85, "live", True)]:
        with patch("backend.app.storage.now", return_value=at(offset).isoformat()):
            store.write("metric", {"historical": historical}, source=source)
    copy = tmp_path / "backup.sqlite3"
    backup(store.path, copy)
    store.close()
    existing_bytes = copy.read_bytes()

    report = build_report(copy, START, at(120), maintenance=[(at(30), at(50))])
    assert report["database_integrity"] == "ok"
    assert report["expected_monitoring_seconds"] == 100
    assert report["sample_coverage_percent"] == 80
    assert report["sample_count"] == 7
    assert report["unexpected_gaps"] == [
        {"start": at(75).isoformat(), "end": at(90).isoformat(), "seconds": 15},
        {"start": at(115).isoformat(), "end": at(120).isoformat(), "seconds": 5},
    ]
    assert not report["meets_99_percent_coverage"]
    assert report["service"] == {
        "probes": 6,
        "unavailable_reason": None,
        "http_failures": 2,
        "transport_failures": 1,
        "outages": 3,
        "recoveries": 1,
        "outages_without_observed_recovery": 2,
    }
    assert "private" not in json.dumps(report)
    assert copy.read_bytes() == existing_bytes
    assert not any(tmp_path.glob("backup.sqlite3-*"))
    wal = tmp_path / "backup.sqlite3-wal"
    wal.touch()
    assert build_report(copy, START, at(120))["database_integrity"] == "ok"
    assert wal.read_bytes() == b""
    wal.write_bytes(b"pending")
    with pytest.raises(ValueError, match="pending journal"):
        build_report(copy, START, at(120))


def test_empty_backup_and_invalid_report_windows(tmp_path):
    store = Store(tmp_path)
    copy = tmp_path / "backup.sqlite3"
    backup(store.path, copy)
    store.close()

    report = build_report(copy, START, at(15))
    assert report["sample_coverage_percent"] == 0
    assert report["service"]["unavailable_reason"]
    assert report["unexpected_gaps"] == [
        {"start": START.isoformat(), "end": at(15).isoformat(), "seconds": 15}
    ]
    with pytest.raises(ValueError, match="entire report"):
        build_report(copy, START, at(15), maintenance=[(START, at(15))])
    with pytest.raises(ValueError, match="disjoint"):
        build_report(
            copy, START, at(20), maintenance=[(at(3), at(10)), (at(5), at(15))]
        )
    with pytest.raises(ValueError, match="UTC"):
        utc_time("2026-01-01T06:00:00+06:00")
    assert utc_time("2026-01-01T00:00:00Z") == START


def test_replay_exports_service_recovery_and_does_not_infer_one_after_a_gap():
    samples = [
        {
            "timestamp": at(seconds).isoformat(),
            "interval_seconds": 10,
            "interface": "private-device",
            "connected": True,
            "service": service,
        }
        for seconds, service in [
            (0, probe(0, 204)),
            (30, probe(30, 503)),
            (40, probe(30, 503)),
            (60, probe(60, 204)),
            (90, probe(90, None)),
            (200, probe(200, 204)),
        ]
    ]
    report = replay(samples, [], START.isoformat(), at(210).isoformat())
    events = report["events"]
    assert not any(event["category"] == "link" for event in events)
    service = [event for event in events if event["category"] == "service"]
    assert [event["type"] for event in service] == [
        "service_failed",
        "service_recovered",
        "service_failed",
    ]
    assert [event["type"] for event in events if event["category"] == "gap"] == [
        "collection_resumed",
    ]
    assert [event["headline"] for event in service] == [
        "Configured service returned an unsuccessful HTTP response",
        "Configured service recovered",
        "Configured service did not respond",
    ]
    assert [event["detail"]["http_status"] for event in service] == [503, 204, None]
    assert "private" not in json.dumps(report)


def test_replay_distinguishes_link_recovery_from_empty_history():
    rows = [
        {
            "timestamp": at(index * 10).isoformat(),
            "interface": "private-device",
            "connected": state,
        }
        for index, state in enumerate((True, False, True))
    ]
    start, end = START.isoformat(), at(30).isoformat()
    report = replay(rows, [], start, end)
    assert [event["type"] for event in report["events"]] == ["link_down", "link_up"]
    assert "private-device" not in json.dumps(report)
    assert replay([], [], start, end) == {
        "start": start,
        "end": end,
        "samples": [],
        "events": [],
    }
