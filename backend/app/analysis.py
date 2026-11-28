"""Explainable health and local, source-specific anomaly detection."""

from collections.abc import Sequence
from datetime import UTC, datetime
from importlib.metadata import version
from statistics import median
from time import perf_counter
from uuid import uuid4

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest
from sklearn.impute import SimpleImputer
from sklearn.metrics import confusion_matrix, precision_recall_fscore_support
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import RobustScaler

from .alerts import AlertGate, corroborated
from .schemas import HealthWeights

WEIGHTS: dict[str, int] = HealthWeights().model_dump()
# Best and worst anchors. Scores interpolate between them.
ANCHORS = {
    "latency_ms": (20, 250),
    "loss_percent": (0, 15),
    "stability_percent": (100, 60),
    "dns_ms": (25, 400),
    "signal_dbm": (-45, -88),
    "throughput_mbps": (100, 0),
}
MODEL_FORMAT = 1
FEATURES = (
    *WEIGHTS,
    "jitter_ms",
    "download_mbps",
    "upload_mbps",
    "interruptions",
    "latency_mean_ms",
    "latency_std_ms",
    "traffic_std_mbps",
    "latency_deviation_ms",
)


def health(row: dict, weights: dict[str, int] | None = None) -> dict:
    values = {}
    for name, weight in (weights or WEIGHTS).items():
        value = row.get(name)
        if value is None:
            continue
        best, worst = ANCHORS[name]
        quality = 1 - max(0, min(1, (value - best) / (worst - best)))
        values[name] = {
            "quality": round(100 * quality, 1),
            "weight": weight,
            "deduction": round(weight * (1 - quality), 1),
        }
    coverage = sum(item["weight"] for item in values.values())
    score = None
    if values.keys() >= {
        "latency_ms",
        "loss_percent",
        "stability_percent",
    }:
        score = round(
            sum(x["quality"] * x["weight"] for x in values.values()) / coverage
        )
    category = next(
        (
            label
            for floor, label in (
                (90, "Excellent"),
                (75, "Good"),
                (60, "Fair"),
                (40, "Poor"),
                (0, "Critical"),
            )
            if score is not None and score >= floor
        ),
        "Insufficient data",
    )
    return {
        "score": score,
        "coverage": coverage,
        "category": category,
        "factors": values,
    }


def deviations(row: dict, history: Sequence[dict]) -> list[dict]:
    result = []
    floors = {
        "latency_ms": 10,
        "jitter_ms": 5,
        "loss_percent": 2,
        "dns_ms": 10,
        "signal_dbm": 4,
        "throughput_mbps": 2,
    }
    for key, floor in floors.items():
        observations = [item[key] for item in history if item.get(key) is not None]
        current = row.get(key)
        if current is None or len(observations) < 12:
            continue
        center = median(observations)
        mad = median(abs(value - center) for value in observations)
        distance = abs(current - center)
        robust_z = distance / (1.4826 * mad) if mad else None
        if distance >= floor and (robust_z is None or robust_z >= 3.5):
            result.append(
                {
                    "metric": key,
                    "value": current,
                    "median": center,
                    "mad": mad,
                    "robust_z": robust_z,
                }
            )
    return result


def diagnostics(
    row: dict, settings: dict, anomalies: list[dict], completed: dict | None = None
) -> list[dict]:
    findings = []

    def add(
        code: str,
        title: str,
        severity: str,
        evidence: dict,
        hypothesis: str,
        alternative: str,
        action: str,
        verification: str,
        confidence: str = "Moderate",
    ) -> None:
        findings.append(
            dict(
                code=code,
                title=title,
                severity=severity,
                evidence=evidence,
                hypothesis=hypothesis,
                alternatives=[alternative],
                action=action,
                verification=verification,
                confidence=confidence,
            )
        )

    if row.get("connected") is False:
        add(
            "link",
            "Interface is down",
            "critical",
            {"connected": False},
            "The selected interface has no link.",
            "The interface may have been disabled or removed.",
            "Check the interface and reconnect.",
            "interface",
            "High",
        )
    if row.get("gateway_reachable") is False:
        add(
            "gateway",
            "Gateway did not answer",
            "warning",
            {"gateway_reachable": False},
            "The local gateway may be unreachable.",
            "The gateway may filter ICMP.",
            "Check link status and verify the default route.",
            "gateway",
        )
    if row.get("dns_success") is False:
        add(
            "dns",
            "DNS query failed",
            "warning",
            {"dns_success": False},
            "The configured name or resolver may be unavailable.",
            "An upstream connection can also interrupt DNS.",
            "Compare the DNS check with gateway reachability.",
            "dns",
        )
    for key, limit, lower, title, action, check in (
        (
            "latency_ms",
            settings["latency_limit_ms"],
            False,
            "Elevated gateway latency",
            "Compare readings close to the AP.",
            "gateway",
        ),
        (
            "loss_percent",
            5,
            False,
            "Packet loss above threshold",
            "Check signal and compare with a wired connection.",
            "reliability",
        ),
        (
            "signal_dbm",
            -72,
            True,
            "Weak Wi-Fi signal",
            "Move closer to the access point and compare readings.",
            "interface",
        ),
        (
            "dns_ms",
            settings["dns_limit_ms"],
            False,
            "Slow DNS resolution",
            "Repeat the configured DNS check.",
            "dns",
        ),
    ):
        value = row.get(key)
        if value is not None and (value < limit if lower else value > limit):
            add(
                key,
                title,
                "warning",
                {key: value, "threshold": limit},
                "The measured metric crossed its configured or documented threshold.",
                "Transient traffic or interference may affect the reading.",
                action,
                check,
            )
    neighbors = row.get("channel_neighbors")
    if neighbors and neighbors["other_visible_bss"] >= 3:
        add(
            "channel-overlap",
            "Several nearby access points share channel space",
            "info",
            neighbors,
            "Visible neighboring access points may compete for airtime.",
            "Visible access points can be idle. The count is only an overlap estimate.",
            "Compare candidate channels in Wi-Fi Analyzer and verify latency during normal use.",
            "reliability",
            "Low",
        )
    for change in anomalies:
        if change["metric"] == "throughput_mbps" and change["value"] < change["median"]:
            add(
                "bandwidth",
                "Throughput below its measured baseline",
                "warning",
                change,
                "Delivered throughput declined relative to the recent baseline.",
                "A change in offered traffic can also reduce throughput.",
                "Repeat the transfer under a comparable load.",
                "throughput",
            )
    service = row.get("service") or {}
    if isinstance(service.get("http_status"), int) and service["http_status"] >= 400:
        add(
            "service-response",
            "Configured service returned an HTTP error",
            "warning",
            {
                "http_status": service["http_status"],
                "observed_at": service.get("observed_at"),
            },
            "The application or its proxy responded with an error.",
            "The configured path or request method may be rejected by the application.",
            "Compare the HTTP check with service and proxy logs.",
            "http",
            "High",
        )
    if row.get("interruptions", 0) >= 2:
        add(
            "unstable-link",
            "Repeated link interruptions",
            "warning",
            {"interruptions": row["interruptions"], "interface": row.get("interface")},
            "The selected link went down repeatedly during recent samples.",
            "An operator disconnect or interface reconfiguration can produce the same pattern.",
            "Compare incident replay with interface and access point events.",
            "reliability",
        )
    if service.get("reachable") is False and row.get("gateway_reachable") is True:
        add(
            "service-path",
            "Configured service is unreachable",
            "warning",
            {
                "gateway_reachable": True,
                "endpoint_response": False,
                "observed_at": service.get("observed_at"),
            },
            "The path beyond the gateway or the destination service may be unavailable.",
            "The service may reject a request or the name may resolve incorrectly.",
            "Compare the service TCP and DNS checks.",
            "http",
        )
    if completed:
        context = completed.get("context") or {}
        same_interface = not context.get("interface") or context[
            "interface"
        ] == row.get("interface")
        for result in completed["results"] if same_interface else []:
            stamp = result.get("executed_at")
            if (
                not stamp
                or result.get("status") != "FAIL"
                and not result.get("failure_code")
            ):
                continue
            age = (datetime.now(UTC) - datetime.fromisoformat(stamp)).total_seconds()
            if not 0 <= age <= 3600:
                continue
            evidence = {
                "run": completed["id"],
                "executed_at": stamp,
                **{
                    key: value
                    for key, value in (result.get("result") or {}).items()
                    if key != "transitions"
                },
            }
            check = result.get("check")
            if result.get("failure_code") == "certificate_verification":
                add(
                    "tls",
                    "TLS certificate verification failed",
                    "warning",
                    {**evidence, "certificate_verified": False},
                    "The HTTPS certificate could not be verified.",
                    "A hostname mismatch, incorrect clock or missing trust anchor can cause this.",
                    "Verify the hostname, system clock and certificate chain.",
                    "tls",
                    "High",
                )
            elif check in ("dns_server", "dns", "tcp", "http", "service_watch"):
                causes = {
                    "dns_server": (
                        "The authorized resolver did not answer the diagnostic query.",
                        "UDP filtering or a route failure can also prevent a response.",
                    ),
                    "dns": (
                        "The configured service name failed to resolve.",
                        "The name may be absent, or the resolver may be unreachable.",
                    ),
                    "tcp": (
                        "A connection to the configured service could not be established.",
                        "The service may be offline or the path may filter connections.",
                    ),
                    "http": (
                        "The configured path did not pass its HTTP check.",
                        "The application, proxy or upstream connection may be responsible.",
                    ),
                    "service_watch": (
                        "One or more service checks failed during the observation window.",
                        "A service restart or transient path failure can interrupt responses.",
                    ),
                }
                cause, alternative = causes[check]
                add(
                    "test-" + check,
                    result.get("name", check) + " failed in the recent suite",
                    "warning",
                    {**evidence, "observation": result.get("explanation")},
                    cause,
                    alternative,
                    result.get("recommendation")
                    or "Repeat the check and compare service logs.",
                    check,
                )
    for anomaly in anomalies:
        add(
            "baseline-" + anomaly["metric"],
            "Deviation from recent baseline",
            "info",
            anomaly,
            "The measured metric changed relative to recent observations.",
            "A change in workload can shift the baseline.",
            "Compare with subsequent samples.",
            "reliability",
            "Low",
        )
    if (model := row.get("model")) and model.get("alert_active"):
        add(
            "ml-baseline",
            "Sustained anomaly with supporting evidence",
            "info",
            model,
            "Repeated model signals coincide with independently observed degradation.",
            "A routine workload change can produce a similar score.",
            "Check the statistical measurements before deciding on a cause.",
            "reliability",
            "Low",
        )
    return findings


class Model:
    def __init__(self) -> None:
        self.pipeline = None
        self.version: str | None = None
        self.columns: list[str] = []
        self.samples = 0
        self.training_interface: str | None = None

    def fit(self, rows: list[dict], minimum: int, interface: str | None = None) -> None:
        frame = pd.DataFrame(rows).reindex(columns=list(FEATURES)).astype(float)
        observed = frame.notna().sum()
        columns = [name for name in FEATURES if observed[name] >= minimum]
        if len(rows) < minimum or len(columns) < 2:
            raise ValueError(
                f"At least {minimum} observations on two features are required"
            )
        observations = frame[columns].dropna(how="all")
        if (observations.nunique() > 1).sum() < 2:
            raise ValueError(
                "At least two measured features must vary during the baseline"
            )
        pipeline = make_pipeline(
            SimpleImputer(strategy="median"),
            RobustScaler(),
            IsolationForest(
                n_estimators=100, random_state=42, contamination="auto", n_jobs=1
            ),
        )
        pipeline.fit(observations)
        self.pipeline, self.columns, self.samples = pipeline, columns, len(observations)
        self.version = uuid4().hex[:12]
        self.training_interface = interface

    def snapshot(self, rows: list[dict], minimum: int) -> dict:
        return {
            "format": MODEL_FORMAT,
            "sklearn": version("scikit-learn"),
            "version": self.version,
            "minimum": minimum,
            "interface": self.training_interface,
            "features": self.columns,
            "samples": self.samples,
            "baseline": [
                {name: row[name] for name in self.columns if row.get(name) is not None}
                for row in rows
            ],
        }

    @classmethod
    def restore(cls, snapshot: dict) -> "Model":
        if snapshot["format"] != MODEL_FORMAT or snapshot["sklearn"] != version(
            "scikit-learn"
        ):
            raise ValueError("Saved model is incompatible with this runtime")
        baseline = snapshot["baseline"]
        if not isinstance(baseline, list) or not 60 <= len(baseline) <= 1500:
            raise ValueError("Saved model baseline size is invalid")
        candidate = cls()
        candidate.fit(baseline, snapshot["minimum"], snapshot["interface"])
        candidate.version = snapshot["version"]
        return candidate

    def infer(self, row: dict) -> dict | None:
        if (
            self.pipeline is None
            or sum(row.get(name) is not None for name in self.columns) < 2
        ):
            return None
        if (
            self.training_interface is not None
            and row.get("interface") != self.training_interface
        ):
            return None
        frame = pd.DataFrame([row]).reindex(columns=self.columns).astype(float)
        score = float(self.pipeline.decision_function(frame)[0])
        return {"score": round(score, 6), "anomaly": score < 0, "version": self.version}


def fit_live(rows: list[dict], minimum: int, interface: str) -> Model:
    candidate = Model()
    candidate.fit(rows, minimum, interface)
    return candidate


def evaluate() -> dict:
    random = np.random.default_rng(76)
    baseline = [
        {
            "latency_ms": float(random.normal(24, 3)),
            "loss_percent": float(random.uniform(0, 0.8)),
            "signal_dbm": float(random.normal(-48, 2)),
            "dns_ms": float(random.normal(35, 6)),
            "throughput_mbps": float(random.normal(70, 4)),
            "jitter_ms": float(random.uniform(2, 7)),
            "stability_percent": float(random.uniform(98, 100)),
        }
        for _ in range(368)
    ]
    model = Model()
    model.fit(baseline[:120], 120)
    scenarios = [
        ("latency_ms", 240),
        ("loss_percent", 20),
        ("throughput_mbps", 5),
        ("signal_dbm", -83),
        ("dns_ms", 1500),
        ("stability_percent", 60),
        ("jitter_ms", 60),
    ]
    holdout = baseline[120:200]
    degraded = [
        {**row, key: value} for row, (key, value) in zip(holdout[:70], scenarios * 10)
    ]
    start = perf_counter()
    predictions = [
        int(bool((model.infer(row) or {}).get("anomaly"))) for row in holdout + degraded
    ]
    latency = (perf_counter() - start) * 1000 / len(predictions)
    expected = [0] * len(holdout) + [1] * len(degraded)
    p, r, f, _ = precision_recall_fscore_support(
        expected, predictions, average="binary", zero_division=0
    )
    matrix = confusion_matrix(expected, predictions, labels=[0, 1])
    gate = AlertGate()
    healthy_alerts = 0
    detected: set[int] = set()
    sequence: list[tuple[dict, int | None]] = [(record, None) for record in holdout]
    for case_index, (field, value) in enumerate(scenarios):
        offset = 200 + 24 * case_index
        sequence.extend((record, None) for record in baseline[offset : offset + 12])
        sequence.extend(
            ({**record, field: value}, case_index)
            for record in baseline[offset + 12 : offset + 24]
        )
    recent = baseline[108:120].copy()
    for index, (record, case) in enumerate(sequence):
        raw = model.infer(record) or {}
        signal = corroborated(record, deviations(record, recent[-48:]))
        if gate.update(
            at=index * 30,
            interval=30,
            flagged=bool(raw.get("anomaly")),
            corroborated=signal,
        ):
            if case is None:
                healthy_alerts += 1
            else:
                detected.add(case)
        recent.append(record)
    healthy_hours = sum(case is None for _, case in sequence) * 30 / 3600
    return {
        "precision": p,
        "recall": r,
        "f1": f,
        "confusion_matrix": matrix.tolist(),
        "false_positive_rate": matrix[0, 1].item() / len(holdout),
        "inference_ms": round(latency, 3),
        "training_samples": 120,
        "evaluation_samples": len(expected),
        "source": "simulated",
        "alert_policy": {
            "healthy_alerts": healthy_alerts,
            "healthy_observed_hours": round(healthy_hours, 3),
            "false_alerts_per_healthy_hour": round(healthy_alerts / healthy_hours, 3),
            "scenarios_detected": len(detected),
            "scenarios_total": len(scenarios),
        },
    }
