"""Evidence rules shared by guided troubleshooting and incident replay."""

from datetime import UTC, datetime, timedelta
from statistics import median

from .schemas import Check
from .service_timeline import service_probes, service_transitions
from .testing import CATALOG

CHECKS: tuple[Check, ...] = ("interface", "reliability", "dns", "tcp", "http", "tls")
LAYERS = {
    "interface": "Local link",
    "reliability": "Gateway",
    "dns": "Name resolution",
    "tcp": "Service connection",
    "http": "Application response",
    "tls": "Certificate validation",
}
EVIDENCE = {
    "interface": "The selected network interface reported an active link.",
    "reliability": "The default gateway answered every probe in this short run.",
    "dns": "The configured service name resolved within the configured threshold.",
    "tcp": "The configured service accepted a TCP connection.",
    "http": "The configured service returned a successful HTTP response.",
    "tls": "The configured HTTPS certificate passed verification.",
}
CHANGES = {
    "reconnect": "Reconnect the selected interface once, then wait for it to come back up.",
    "signal": "Move closer to the same access point, then wait for the link to settle.",
    "repeat": "Leave the network as it is and repeat the checks to see whether the symptom recurs.",
}
AVAILABLE = {"PASS", "FAIL", "WARNING"}


def evidence(run: dict | None) -> list[dict]:
    if not run:
        return []
    return [
        {
            "check": result["check"],
            "layer": LAYERS[result["check"]],
            "status": result["status"],
            "observation": EVIDENCE[result["check"]]
            if result["status"] == "PASS"
            else result.get("explanation"),
            "metrics": result.get("result"),
        }
        for result in run["results"]
        if result["check"] in LAYERS
    ]


def recommendation(run: dict | None) -> str:
    failed = {
        row["check"] for row in evidence(run) if row["status"] in {"FAIL", "WARNING"}
    }
    if "interface" in failed:
        return "reconnect"
    if "reliability" in failed:
        return "signal" if (run or {}).get("context", {}).get("wifi") else "reconnect"
    return "repeat"


def metric_deltas(before: dict | None, after: dict | None) -> dict[str, float]:
    def value(data: dict, metric: str) -> float | None:
        reading = data.get(metric)
        if metric == "latency_ms" and isinstance(reading, list) and reading:
            return median(reading)
        if isinstance(reading, bool) or not isinstance(reading, (int, float)):
            return None
        return float(reading)

    if not before or not after:
        return {}
    changes = {}
    for metric in (
        "latency_ms",
        "loss_percent",
        "jitter_ms",
        "dns_ms",
        "connection_ms",
        "response_ms",
    ):
        initial, repeated = value(before, metric), value(after, metric)
        if initial is not None and repeated is not None:
            label = "median_latency_ms" if metric == "latency_ms" else metric
            changes[label] = round(repeated - initial, 2)
    return changes


def compare(before: dict | None, after: dict | None) -> dict | None:
    if not before or not after or after["status"] == "RUNNING":
        return None
    context = before.get("context") or {}
    same_context = bool(context.get("interface")) and context == after.get("context")
    initial = {row["check"]: row for row in evidence(before)}
    results = []
    for current in evidence(after):
        earlier = initial.get(current["check"])
        if earlier is None:
            continue
        old, new = earlier["status"], current["status"]
        comparable = same_context and old in AVAILABLE and new in AVAILABLE
        rank = {"FAIL": 0, "WARNING": 1, "PASS": 2}
        outcome = "Inconclusive"
        if comparable:
            outcome = (
                "Improved"
                if rank[new] > rank[old]
                else "Regressed"
                if rank[new] < rank[old]
                else "Same check status"
            )
        results.append(
            {
                "layer": current["layer"],
                "before": old,
                "after": new,
                "before_metrics": earlier["metrics"],
                "after_metrics": current["metrics"],
                "delta": metric_deltas(earlier["metrics"], current["metrics"])
                if comparable
                else {},
                "outcome": outcome,
            }
        )
    return {"comparable_context": same_context, "checks": results}


def utc(value: datetime) -> str:
    return value.astimezone(UTC).isoformat()


METRICS = (
    "latency_ms",
    "loss_percent",
    "jitter_ms",
    "signal_dbm",
    "download_mbps",
    "upload_mbps",
)


def replay(rows: list[dict], runs: list[dict], start: str, end: str) -> dict:
    points = []
    events: list[dict] = []
    aliases: dict[str, str] = {}

    def event(
        timestamp: str,
        category: str,
        event_type: str,
        headline: str,
        detail: dict | None = None,
    ) -> None:
        if start <= timestamp <= end:
            events.append(
                {
                    "timestamp": timestamp,
                    "category": category,
                    "type": event_type,
                    "headline": headline,
                    "detail": detail,
                }
            )

    previous: dict | None = None
    for row in rows:
        timestamp = row["timestamp"]
        adapter = row.get("interface")
        alias = (
            aliases.setdefault(adapter, f"Interface {len(aliases) + 1}")
            if adapter
            else None
        )
        if previous:
            same_interface = adapter == previous.get("interface")
            gap = (
                datetime.fromisoformat(timestamp)
                - datetime.fromisoformat(previous["timestamp"])
            ).total_seconds()
            previous_ap = (previous.get("wifi") or {}).get("bssid")
            ap = (row.get("wifi") or {}).get("bssid")
            if gap > max(15, 3 * (previous.get("interval_seconds") or 5)):
                event(
                    timestamp,
                    "gap",
                    "collection_resumed",
                    "Measurements resumed after a gap",
                    {"seconds": round(gap)},
                )
            if not same_interface:
                event(
                    timestamp,
                    "interface",
                    "interface_changed",
                    "Selected interface changed",
                    {"interface": alias},
                )
            if same_interface and previous.get("connected") != row.get("connected"):
                state = {
                    True: ("link_up", "Link came up"),
                    False: ("link_down", "Link went down"),
                    None: ("link_unknown", "Link state became unavailable"),
                }
                event_type, headline = state[row.get("connected")]
                event(timestamp, "link", event_type, headline, {"interface": alias})
            if same_interface and previous_ap and ap and ap != previous_ap:
                event(
                    timestamp,
                    "roam",
                    "access_point_changed",
                    "Associated access point changed",
                    {"interface": alias},
                )
            previous_codes = {
                finding["code"] for finding in previous.get("diagnostics", [])
            }
        else:
            previous_codes = set()
        for finding in row.get("diagnostics", []):
            if finding["code"] not in previous_codes:
                # Titles are product text; evidence can include network identifiers.
                event(
                    timestamp,
                    "finding",
                    "finding_started",
                    finding["title"],
                    {"severity": finding["severity"]},
                )
        if start <= timestamp <= end:
            points.append(
                {
                    "timestamp": timestamp,
                    "interface": alias,
                    "connected": row.get("connected"),
                    **{key: row.get(key) for key in METRICS},
                }
            )
        previous = row
    interval = (rows[-1].get("interval_seconds") or 5) if rows else 5
    probes = service_probes(row.get("service") for row in rows)
    for transition, probe in service_transitions(
        probes, max_gap=timedelta(seconds=max(60, 2 * (30 + interval)))
    ):
        if transition == "recovery":
            headline = "Configured service recovered"
        elif probe.http_status is None:
            headline = "Configured service did not respond"
        else:
            headline = "Configured service returned an unsuccessful HTTP response"
        event(
            utc(probe.at),
            "service",
            "service_recovered" if transition == "recovery" else "service_failed",
            headline,
            {"http_status": probe.http_status},
        )
    for run in runs:
        for result in run["results"]:
            if result.get("executed_at") and result["check"] in CATALOG:
                event(
                    result["executed_at"],
                    "test",
                    "test_result",
                    LAYERS.get(result["check"], CATALOG[result["check"]][0]) + " check",
                    {"status": result["status"]},
                )
    events.sort(key=lambda item: item["timestamp"])
    return {"start": start, "end": end, "samples": points, "events": events}
