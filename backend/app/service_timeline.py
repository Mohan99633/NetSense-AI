"""Interpret persisted service probes without carrying state across observation gaps."""

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal


@dataclass(frozen=True)
class ServiceProbe:
    at: datetime
    http_status: int | None

    @property
    def healthy(self) -> bool:
        return self.http_status is not None and 200 <= self.http_status < 300


def service_probes(values: Iterable[dict | None]) -> Iterator[ServiceProbe]:
    """Yield each distinct probe once, even when the collector repeats it in samples."""
    previous = None
    for value in values:
        if not value or not isinstance(value.get("observed_at"), str):
            continue
        try:
            at = datetime.fromisoformat(value["observed_at"])
        except ValueError:
            continue
        if at.utcoffset() is None or (previous is not None and at <= previous):
            continue
        status = value.get("http_status")
        if type(status) is int and 100 <= status <= 599:
            probe = ServiceProbe(at, status)
        elif status is None and value.get("reachable") is False:
            probe = ServiceProbe(at, None)
        else:
            continue
        previous = at
        yield probe


def service_transitions(
    probes: Iterable[ServiceProbe], max_gap: timedelta
) -> Iterator[tuple[Literal["outage", "recovery"], ServiceProbe]]:
    previous = None
    for probe in probes:
        if previous is None or probe.at - previous.at > max_gap:
            if not probe.healthy:
                yield "outage", probe
        elif probe.healthy != previous.healthy:
            yield ("recovery" if probe.healthy else "outage"), probe
        previous = probe
