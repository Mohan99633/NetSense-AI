"""Host measurement readiness and chronological evaluation of operator-labeled sessions."""

from datetime import datetime

from . import analysis
from .alerts import AlertGate, corroborated


def readiness(
    row: dict, capabilities: dict, service_configured: bool, monitor: str
) -> dict:
    live = bool(row) and not row.get("historical") and monitor == "Collecting"
    tools = capabilities["tools"]
    wifi = row.get("wifi") or {}
    checks = [
        (
            "Interface",
            live and bool(row.get("interface")),
            "Waiting for a fresh sample with a selected interface.",
        ),
        (
            "Traffic counters",
            live and row.get("download_mbps") is not None,
            "Two valid counter samples are required.",
        ),
        (
            "Gateway latency",
            live and row.get("latency_ms") is not None,
            "The ping utility is missing."
            if not tools.get("ping")
            else (row.get("unavailable_reasons") or {}).get(
                "latency_ms", "Waiting for a timed reply from the default gateway."
            ),
        ),
        (
            "Wi-Fi link",
            live and wifi.get("status") == "available",
            wifi.get("reason") or "Connect to Wi-Fi on a supported adapter.",
        ),
        (
            "Wi-Fi roaming",
            live and bool(wifi.get("bssid")),
            "A connected adapter must report its access point.",
        ),
        (
            "Service response",
            live and bool((row.get("service") or {}).get("reachable")),
            "Waiting for an HTTP response."
            if service_configured
            else "Configure NETSENSE_TEST_URL to test an authorized service.",
        ),
    ]
    return {
        "platform": capabilities["platform"],
        "monitor": monitor,
        "checks": [
            {
                "name": name,
                "observed": seen,
                "detail": "Verified from a live sample." if seen else reason,
            }
            for name, seen, reason in checks
        ],
    }


def evaluate_sessions(
    sessions: list[dict], observations: dict[str, list[dict]]
) -> dict:
    ordered = sorted(sessions, key=lambda item: item["start"])
    training: list[dict] = []
    holdout = []
    for session in ordered:
        rows = observations[session["id"]]
        if len(training) < 60:
            if session["label"] == "healthy":
                training.extend(rows)
        else:
            holdout.append(session)
    if len(training) < 60 or {item["label"] for item in holdout} != {
        "healthy",
        "issue",
    }:
        raise ValueError(
            "Collect at least 60 healthy baseline samples, then separate later healthy and issue sessions."
        )
    model = analysis.Model()
    model.fit(training, 60, ordered[0]["interface"])
    history = training[-48:]
    raw_normal_flags = normal_scored = healthy_alerts = issue_recalled = 0
    observed_seconds = 0.0
    rule_detected_sessions = 0
    for session in holdout:
        # Reset at session boundaries. Time between captures is unobserved.
        gate = AlertGate()
        previous = None
        detected = False
        rule_detected = False
        for row in observations[session["id"]]:
            rule_detected |= any(
                item["severity"] in ("warning", "critical")
                and item["code"] != "ml-baseline"
                for item in row.get("diagnostics", [])
            )
            scored = model.infer(row)
            at = datetime.fromisoformat(row["timestamp"]).timestamp()
            interval = row.get("interval_seconds") or 5
            if session["label"] == "healthy" and scored:
                normal_scored += 1
                raw_normal_flags += int(scored["anomaly"])
                if previous is not None and 0 < at - previous <= max(15, 3 * interval):
                    observed_seconds += at - previous
                previous = at
            else:
                previous = None
            emitted = gate.update(
                at=at,
                interval=interval,
                flagged=bool(scored and scored["anomaly"]),
                corroborated=corroborated(row, analysis.deviations(row, history)),
            )
            if emitted and session["label"] == "healthy":
                healthy_alerts += 1
            detected |= emitted
            history = [*history[-47:], row]
        if rule_detected and session["label"] == "issue":
            rule_detected_sessions += 1
        if detected and session["label"] == "issue":
            issue_recalled += 1
    if not observed_seconds:
        raise ValueError(
            "Later healthy sessions need consecutive scorable observations."
        )
    return {
        "source": "live",
        "training_samples": len(training),
        "holdout_sessions": len(holdout),
        "normal_samples_scored": normal_scored,
        "raw_normal_flag_rate": raw_normal_flags / normal_scored,
        "healthy_observed_hours": round(observed_seconds / 3600, 4),
        "healthy_alerts": healthy_alerts,
        "false_alerts_per_healthy_hour": round(
            healthy_alerts * 3600 / observed_seconds, 3
        ),
        "issue_sessions_with_rule_findings": rule_detected_sessions,
        "issue_sessions_detected": issue_recalled,
        "issue_sessions_total": sum(item["label"] == "issue" for item in holdout),
    }
