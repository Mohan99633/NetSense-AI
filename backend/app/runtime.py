"""Background monitoring and serialized diagnostic runs."""

import asyncio
import hashlib
import ipaddress
import logging
import math
import time
from datetime import UTC, datetime
from statistics import mean, pstdev
from uuid import uuid4

import dns.exception
import httpx

from . import analysis, network
from .alerts import AlertGate, corroborated
from .jobs import Jobs
from .schemas import RunRequest, Settings
from .storage import Store, now
from .testing import CATALOG, Checks


class Runtime:
    def __init__(self, store: Store, checks: Checks):
        self.store = store
        self.checks = checks
        saved = store.get("settings", "settings") or {}
        self.settings = Settings(
            **{key: saved[key] for key in Settings.model_fields if key in saved}
        )
        self.model = analysis.Model()
        self.jobs = Jobs()
        saved_metrics = store.list("metric", limit=1)
        self.latest = saved_metrics[0] if saved_metrics else None
        if self.latest:
            self.latest = {**self.latest, "historical": True}
        self.previous: tuple[str, float, dict] | None = None
        self.listeners: set[asyncio.Queue] = set()
        self.tasks: dict[str, asyncio.Task] = {}
        self.status = "Starting"
        self.last_test = -math.inf
        self.last_prune = -math.inf
        self.next_schedule = time.monotonic()
        self.last_signature: tuple = ()
        self.service_probe_at = -math.inf
        self.service_result: dict = {}
        self.alert_gate = AlertGate()
        self.alert_scope: tuple = ()

    async def sample(self) -> dict:
        route, wifi = await asyncio.gather(
            network.adapter.routes(), network.adapter.wifi()
        )
        items = network.interfaces()
        active = [
            row["name"] for row in items if row["up"] and row["type"] != "loopback"
        ]
        selection = (
            self.settings.interface
            or route.get("interface")
            or (active[0] if len(active) == 1 else None)
        )
        item = next((row for row in items if row["name"] == selection), None)
        gateway = route.get("gateway") if selection == route.get("interface") else None
        if wifi.get("interface") != selection and wifi.get("status") == "available":
            wifi = {
                "status": "unavailable",
                "reason": "The selected interface has no associated Wi-Fi measurement",
            }
        if gateway and item and item["up"]:
            reachable, latency = await network.ping(gateway)
            latency_reason = (
                "The current host could not run a supported ICMP probe"
                if reachable is None
                else "The ICMP probe returned no measurable round-trip time"
            )
        else:
            reachable, latency = None, None
            latency_reason = "The selected interface needs an active default gateway"
        dns_ms = None
        dns_success = None
        name = self.checks.service.hostname if self.checks.service else None
        if name:
            try:
                ipaddress.ip_address(name)
            except ValueError:
                try:
                    dns_ms = await network.dns_probe(name)
                    dns_success = True
                except (dns.exception.DNSException, OSError):
                    dns_success = False
        if self.checks.url and time.monotonic() - self.service_probe_at >= 30:
            self.service_probe_at = time.monotonic()
            try:
                code, duration = await network.http_probe(
                    self.checks.url, method="HEAD"
                )
                self.service_result = {
                    "reachable": True,
                    "http_status": code,
                    "response_ms": duration,
                    "observed_at": now(),
                }
            except (httpx.HTTPError, OSError):
                self.service_result = {
                    "reachable": False,
                    "error": "No valid HTTP response",
                    "observed_at": now(),
                }
        traffic: dict[str, float | None] = {"download_mbps": None, "upload_mbps": None}
        if item and item["up"] and item["counters"]:
            current = (item["name"], time.monotonic(), item["counters"])
            traffic = network.rates(self.previous, current)
            self.previous = current
        else:
            self.previous = None
        history = [
            row
            for row in self.store.list("metric", limit=48)
            if row.get("interface") == selection
        ]
        recent = history[:9]
        replies = [
            value
            for value in [reachable] + [row.get("gateway_reachable") for row in recent]
            if value is not None
        ]
        links = [
            value
            for value in ([item["up"]] if item else [])
            + [row.get("connected") for row in recent]
            if value is not None
        ]
        timings = [
            value
            for value in [latency] + [row.get("latency_ms") for row in recent]
            if value is not None
        ]
        speeds = [
            value
            for value in [traffic["download_mbps"]]
            + [row.get("download_mbps") for row in recent]
            if value is not None
        ]
        connected = item["up"] if item else (False if selection else None)
        latest_throughput = None
        recent_runs = self.store.list("test", limit=5)
        completed = next(
            (
                run
                for run in recent_runs
                if run["status"] not in ("RUNNING", "CANCELLED")
            ),
            None,
        )
        if completed and (completed.get("context") or {}).get(
            "service_fingerprint"
        ) != (
            hashlib.sha256(self.checks.url.encode()).hexdigest()
            if self.checks.url
            else None
        ):
            completed = None
        for run in recent_runs:
            for result in reversed(run.get("results", [])):
                if result["check"] == "throughput" and result["status"] == "PASS":
                    latest_throughput = result["result"].get("throughput_mbps")
                    break
            if latest_throughput is not None:
                break
        row = {
            "interface": selection,
            "interval_seconds": self.settings.interval_seconds,
            "connected": connected,
            "gateway": gateway,
            "dns_servers": route.get("dns", []),
            "wifi": wifi,
            "gateway_reachable": reachable,
            "latency_ms": latency,
            "dns_ms": dns_ms,
            "dns_success": dns_success,
            "service": self.service_result or None,
            "signal_dbm": wifi.get("signal_dbm"),
            **traffic,
            "loss_percent": round(100 * replies.count(False) / len(replies), 2)
            if len(replies) >= 3
            else None,
            "stability_percent": round(100 * links.count(True) / len(links), 2)
            if len(links) >= 3
            else None,
            "jitter_ms": round(
                mean(abs(a - b) for a, b in zip(timings, timings[1:])), 2
            )
            if len(timings) > 1
            else None,
            "latency_mean_ms": round(mean(timings), 2) if timings else None,
            "latency_std_ms": round(pstdev(timings), 2) if len(timings) > 1 else None,
            "latency_deviation_ms": round(latency - mean(timings[1:]), 2)
            if latency is not None and len(timings) > 1
            else None,
            "traffic_std_mbps": round(pstdev(speeds), 6) if len(speeds) > 1 else None,
            "interruptions": sum(not a and b for a, b in zip(links, links[1:])),
            "interface_errors": {
                key: item["counters"][key]
                for key in ("errin", "errout", "dropin", "dropout")
            }
            if item and item["counters"]
            else None,
            "throughput_mbps": None,
            "local_throughput_mbps": latest_throughput,
            "unavailable_reasons": {
                "latency_ms": latency_reason,
                "loss_percent": "Three supported gateway probes are required",
                "stability_percent": "Three observed link states are required",
                "jitter_ms": "Two timed gateway replies are required",
                "dns_ms": "A successful query for a configured service hostname is required",
                "signal_dbm": "A connected adapter reporting signal in dBm is required",
                "download_mbps": "Two valid counter samples on the same active interface are required",
                "upload_mbps": "Two valid counter samples on the same active interface are required",
            },
        }
        if wifi.get("bssid"):
            scans = self.store.list("wifi_scan", limit=1)
            if (
                scans
                and 0
                <= (
                    datetime.now(UTC) - datetime.fromisoformat(scans[0]["timestamp"])
                ).total_seconds()
                <= 120
            ):
                observed = network.channel_neighbors(
                    wifi["bssid"], scans[0]["networks"]
                )
                if observed:
                    row["channel_neighbors"] = {
                        **observed,
                        "observed_at": scans[0]["timestamp"],
                    }
        row["health"] = analysis.health(row, self.settings.health_weights.model_dump())
        row["anomalies"] = analysis.deviations(row, history)
        row["model"] = self.model.infer(row)
        scope = (selection, self.model.version)
        if scope != self.alert_scope:
            self.alert_gate = AlertGate()
            self.alert_scope = scope
        self.alert_gate.update(
            at=time.monotonic(),
            interval=self.settings.interval_seconds,
            flagged=bool((row["model"] or {}).get("anomaly")),
            corroborated=corroborated(row, row["anomalies"]),
        )
        if row["model"]:
            row["model"]["alert_active"] = self.alert_gate.active
        row["diagnostics"] = analysis.diagnostics(
            row, self.settings.model_dump(), row["anomalies"], completed
        )
        signature = (
            connected,
            selection,
            wifi.get("bssid"),
            *(item["code"] for item in row["diagnostics"]),
        )
        if signature != self.last_signature:
            if self.last_signature:
                self.store.write(
                    "event",
                    {
                        "interface": selection,
                        "connected": connected,
                        "kind": "observed_state_change",
                    },
                )
            for finding in row["diagnostics"]:
                self.store.write("diagnostic", finding)
            self.last_signature = signature
        return self.store.write("metric", row)

    async def monitor(self) -> None:
        while True:
            try:
                self.latest = await self.sample()
                self.status = "Collecting"
                for queue in self.listeners.copy():
                    if queue.full():
                        queue.get_nowait()
                    queue.put_nowait(self.latest)
                clock = time.monotonic()
                if clock - self.last_prune > 3600:
                    self.store.prune(self.settings.retention_days)
                    self.last_prune = clock
                if (
                    self.settings.scheduled_minutes
                    and clock >= self.next_schedule
                    and not self.tasks
                ):
                    if clock - self.last_test >= 5:
                        self.launch(
                            RunRequest(checks=["interface", "gateway"], retries=0)
                        )
                        self.next_schedule = (
                            clock + self.settings.scheduled_minutes * 60
                        )
            except Exception as error:
                self.status = "Collection error"
                logging.getLogger(__name__).warning(
                    "Monitoring cycle failed (%s)", type(error).__name__
                )
            await asyncio.sleep(self.settings.interval_seconds)

    def launch(self, request: RunRequest) -> dict:
        key = uuid4().hex
        self.last_test = time.monotonic()
        payload = {
            "status": "RUNNING",
            "started_at": now(),
            "duration_ms": None,
            "checks": list(dict.fromkeys(request.checks)),
            "watch_config": {
                "probes": request.watch_probes,
                "interval_seconds": request.watch_interval_seconds,
            }
            if "service_watch" in request.checks
            else None,
            "results": [],
            "context": {
                "interface": self.settings.interface
                or (self.latest or {}).get("interface"),
                "path_fingerprint": hashlib.sha256(
                    repr(
                        (
                            (self.latest or {}).get("gateway"),
                            ((self.latest or {}).get("wifi") or {}).get("bssid"),
                        )
                    ).encode()
                ).hexdigest(),
                "wifi": ((self.latest or {}).get("wifi") or {}).get("status")
                == "available",
                "service_fingerprint": hashlib.sha256(
                    self.checks.url.encode()
                ).hexdigest()
                if self.checks.url
                else None,
                "latency_limit_ms": self.settings.latency_limit_ms,
                "dns_limit_ms": self.settings.dns_limit_ms,
            },
        }
        row = self.store.write("test", payload, key=key)
        task = asyncio.create_task(self.run(key, payload, request.retries))
        self.tasks[key] = task
        task.add_done_callback(lambda _: self.tasks.pop(key, None))
        return row

    async def run(self, key: str, payload: dict, retries: int) -> None:
        started = time.monotonic()
        settings = self.settings
        last = None
        try:

            def progress(result):
                payload["current"] = result
                self.store.write("test", payload, key=key)

            for check in payload["checks"]:
                if check == "service_watch":
                    config = payload["watch_config"]
                    watched = await self.checks.watch(
                        config["probes"], config["interval_seconds"], progress
                    )
                    payload.pop("current", None)
                    payload["results"].append({**watched, "attempts": 1})
                    self.store.write("test", payload, key=key)
                    continue
                for attempt in range(retries + 1):
                    if attempt:
                        await asyncio.sleep(0.35)
                    last = await self.checks.execute(check, settings)
                    if last["status"] not in ("FAIL", "ERROR"):
                        break
                assert last is not None
                payload["results"].append({**last, "attempts": attempt + 1})
                self.store.write("test", payload, key=key)
                last = None
            outcomes = {item["status"] for item in payload["results"]}
            payload["status"] = next(
                (
                    item
                    for item in (
                        "ERROR",
                        "FAIL",
                        "WARNING",
                        "PASS",
                        "UNSUPPORTED",
                        "SKIPPED",
                    )
                    if item in outcomes
                ),
                "ERROR",
            )
        except asyncio.CancelledError:
            payload["status"] = "CANCELLED"
            partial = payload.pop("current", None)
            if partial:
                payload["results"].append(
                    {
                        **partial,
                        "status": "CANCELLED",
                        "explanation": "Watch cancelled after the recorded observations",
                    }
                )
            for check in payload["checks"][len(payload["results"]) :]:
                payload["results"].append(
                    {
                        "check": check,
                        "name": CATALOG[check][0],
                        "status": "CANCELLED",
                        "target": None,
                        "expected": CATALOG[check][1],
                        "result": None,
                        "executed_at": None,
                        "duration_ms": None,
                        "explanation": "The run was cancelled",
                        "recommendation": "Run the check again if needed.",
                    }
                )
        except Exception as error:
            payload["status"] = "ERROR"
            payload["error"] = type(error).__name__
        finally:
            payload["duration_ms"] = round((time.monotonic() - started) * 1000, 2)
            self.store.write("test", payload, key=key)
