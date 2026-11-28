"""Summarize a completed NetSense SQLite backup without exposing network identifiers."""

import argparse
import json
import sqlite3
from bisect import bisect_left
from collections.abc import Iterator, Sequence
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

from backend.app.service_timeline import (
    ServiceProbe,
    service_probes,
    service_transitions,
)

Window = tuple[datetime, datetime]


def utc_time(value: str) -> datetime:
    timestamp = datetime.fromisoformat(value)
    if timestamp.utcoffset() != timedelta(0):
        raise ValueError("Use UTC timestamps ending in Z or +00:00")
    return timestamp.astimezone(UTC)


def monitored_windows(
    window: Window, maintenance: Sequence[Window]
) -> Iterator[Window]:
    left, end = window
    if left >= end:
        raise ValueError("The report start must be before its end")
    for start, stop in sorted(maintenance):
        if not left <= start < stop <= end:
            raise ValueError(
                "Maintenance windows must be disjoint and inside the report window"
            )
        if left < start:
            yield left, start
        left = stop
    if left < end:
        yield left, end


def uncovered(
    samples: Sequence[datetime], window: Window, grace: timedelta
) -> Iterator[Window]:
    left, right = window
    cursor = left
    for at in samples:
        if at > cursor:
            yield cursor, at
        cursor = max(cursor, min(at + grace, right))
    if cursor < right:
        yield cursor, right


def build_report(
    database: Path,
    start: datetime,
    end: datetime,
    *,
    interval_seconds: int = 10,
    maintenance: Sequence[Window] = (),
) -> dict:
    if not 2 <= interval_seconds <= 300:
        raise ValueError("The interval must be between 2 and 300 seconds")
    windows = list(monitored_windows((start, end), maintenance))
    if not windows:
        raise ValueError("Maintenance covers the entire report window")
    if not database.is_file():
        raise ValueError("Provide a completed SQLite backup file")
    database = database.resolve()
    for suffix in ("-wal", "-journal"):
        sidecar = database.with_name(database.name + suffix)
        if sidecar.exists() and sidecar.stat().st_size:
            raise ValueError("Use a standalone backup without pending journal data")

    # A completed backup is stable and standalone. Immutable read mode avoids WAL/SHM writes.
    uri = database.as_uri() + "?mode=ro&immutable=1"
    with closing(sqlite3.connect(uri, uri=True)) as connection:
        if connection.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError("The backup failed SQLite integrity_check")
        if connection.execute("PRAGMA user_version").fetchone() != (1,):
            raise ValueError("Unsupported NetSense database schema")
        records = connection.execute(
            """
            SELECT timestamp, payload FROM records
            WHERE kind = 'metric' AND source = 'live' AND timestamp >= ? AND timestamp < ?
            ORDER BY timestamp
            """,
            (start.isoformat(), end.isoformat()),
        )
        samples = []
        services = []
        for timestamp, payload in records:
            row = json.loads(payload)
            if row.get("historical"):
                continue
            samples.append(utc_time(timestamp))
            services.append(row.get("service"))
    probes = list(service_probes(services))

    sample_grace = timedelta(seconds=1.5 * interval_seconds)
    service_gap = timedelta(seconds=max(60, 2 * (30 + interval_seconds)))
    expected = 0.0
    sample_count = 0
    included_probes: list[ServiceProbe] = []
    gap_windows: list[Window] = []
    outages = recoveries = 0
    for left, right in windows:
        expected += (right - left).total_seconds()
        segment = samples[bisect_left(samples, left) : bisect_left(samples, right)]
        gap_windows.extend(uncovered(segment, (left, right), sample_grace))
        sample_count += len(segment)
        first = bisect_left(probes, left, key=lambda probe: probe.at)
        last = bisect_left(probes, right, key=lambda probe: probe.at)
        included_probes.extend(probes[first:last])
        for event, _probe in service_transitions(probes[first:last], service_gap):
            outages += event == "outage"
            recoveries += event == "recovery"

    missing = sum((right - left).total_seconds() for left, right in gap_windows)
    coverage = (expected - missing) / expected
    return {
        "source": "live",
        "start": start.isoformat(),
        "end": end.isoformat(),
        "database_integrity": "ok",
        "interval_seconds": interval_seconds,
        "maintenance_seconds": round((end - start).total_seconds() - expected, 3),
        "expected_monitoring_seconds": round(expected, 3),
        "covered_seconds": round(expected - missing, 3),
        "sample_coverage_percent": round(100 * coverage, 4),
        "meets_99_percent_coverage": coverage >= 0.99,
        "sample_count": sample_count,
        "unexpected_gaps": [
            {
                "start": left.isoformat(),
                "end": right.isoformat(),
                "seconds": round((right - left).total_seconds(), 3),
            }
            for left, right in gap_windows
        ],
        "service": {
            "probes": len(included_probes),
            "unavailable_reason": None
            if included_probes
            else "No fresh service probes in the report window",
            "http_failures": sum(
                not probe.healthy and probe.http_status is not None
                for probe in included_probes
            ),
            "transport_failures": sum(
                probe.http_status is None for probe in included_probes
            ),
            "outages": outages,
            "recoveries": recoveries,
            "outages_without_observed_recovery": outages - recoveries,
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("backup", type=Path, help="Completed standalone SQLite backup")
    parser.add_argument("--start", type=utc_time, required=True)
    parser.add_argument("--end", type=utc_time, required=True)
    parser.add_argument("--interval-seconds", type=int, default=10)
    parser.add_argument(
        "--maintenance",
        type=utc_time,
        nargs=2,
        action="append",
        default=[],
        metavar=("START", "END"),
    )
    args = parser.parse_args()
    try:
        report = build_report(
            args.backup,
            args.start,
            args.end,
            interval_seconds=args.interval_seconds,
            maintenance=args.maintenance,
        )
    except sqlite3.Error:
        parser.exit(1, "Could not read or verify the NetSense SQLite backup\n")
    except (json.JSONDecodeError, AttributeError, TypeError):
        parser.exit(1, "The backup contains invalid measurement records\n")
    except ValueError as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
