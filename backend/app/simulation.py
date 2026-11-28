"""Bounded educational queue model and deterministic virtual devices."""

import math
from random import Random
from statistics import mean
from typing import Any

import simpy

from .analysis import health
from .schemas import DeviceRequest, SimulationRequest


def simulate(config: SimulationRequest, *, normal: bool = False) -> dict:
    random = Random(config.seed)
    env = simpy.Environment()
    aps = [simpy.Resource(env, capacity=1) for _ in range(config.access_points)]
    counters = {"sent": 0, "dropped": 0, "received": 0, "switches": 0}
    latencies: list[float] = []
    series: list[dict[str, Any]] = [
        {"second": second, "packets": 0, "latency_ms": 0.0}
        for second in range(config.seconds)
    ]
    distance = min(config.distance_m, 4) if normal else config.distance_m
    signal = config.reference_signal_dbm - 10 * config.path_loss_exponent * math.log10(
        distance
    )
    interference = 0 if normal else config.interference
    rate = max(0.05, config.bandwidth_mbps * (1 - interference))
    loss = (
        0.002
        if normal
        else min(1, config.loss + max(0, -72 - signal) / 100 + interference / 8)
    )
    duration = config.seconds + 0.5

    def packet(index: int, access_point: int, sent_at: float):
        second = min(int(sent_at), config.seconds - 1)
        if (
            not normal
            and config.interruption
            and config.seconds / 3 <= sent_at < config.seconds / 2
            or random.random() < loss
        ):
            counters["dropped"] += 1
            return
        ap = aps[access_point]
        if len(ap.queue) >= config.access_point_capacity:
            counters["dropped"] += 1
            return
        with ap.request() as request:
            yield request
            yield env.timeout(1200 * 8 / (rate * 1e6))
        delay = 8 if normal else config.delay_ms
        jitter = 1 if normal else config.jitter_ms
        yield env.timeout(max(0, delay + random.uniform(-jitter, jitter)) / 1000)
        elapsed = (env.now - sent_at) * 1000
        counters["received"] += 1
        latencies.append(elapsed)
        series[second]["packets"] += 1
        series[second]["latency_ms"] += elapsed

    def client(index: int):
        access_point = index % len(aps)
        while env.now < config.seconds:
            if len(aps) > 1 and not normal and random.random() < interference / 28:
                access_point = (access_point + 1) % len(aps)
                counters["switches"] += 1
            counters["sent"] += 1
            env.process(packet(index, access_point, env.now))
            yield env.timeout(random.expovariate(config.packet_rate))

    for index in range(config.clients):
        env.process(client(index))
    env.run(until=duration)
    for bucket in series:
        bucket["latency_ms"] = (
            round(bucket["latency_ms"] / bucket["packets"], 2)
            if bucket["packets"]
            else None
        )
    latency = round(mean(latencies), 2) if latencies else None
    loss_percent = round(100 * counters["dropped"] / counters["sent"], 2)
    metrics = {
        "latency_ms": latency,
        "jitter_ms": round(
            mean(abs(a - b) for a, b in zip(latencies, latencies[1:])), 2
        )
        if len(latencies) > 1
        else None,
        "loss_percent": loss_percent,
        "stability_percent": round(100 * (1 - 1 / 6), 2)
        if config.interruption and not normal
        else 100,
        "signal_dbm": round(signal, 2),
        "dns_ms": None
        if config.dns_failure and not normal
        else round((8 if normal else config.delay_ms) + 12, 2),
        "dns_success": normal or not config.dns_failure,
        "throughput_mbps": round(
            counters["received"] * 1200 * 8 / config.seconds / 1e6, 3
        ),
    }
    return {
        "source": "simulated",
        "metrics": metrics,
        "health": health(metrics),
        "series": series,
        "checks": [
            {
                "name": "Latency ≤ 120 ms",
                "status": "SKIPPED"
                if latency is None
                else "PASS"
                if latency <= 120
                else "FAIL",
            },
            {
                "name": "Packet loss ≤ 5%",
                "status": "PASS" if loss_percent <= 5 else "FAIL",
            },
        ],
        **counters,
        "in_flight": counters["sent"] - counters["received"] - counters["dropped"],
    }


def comparison(config: SimulationRequest) -> dict:
    normal = simulate(config, normal=True)
    degraded = simulate(config)
    # A simulated baseline can only produce simulated findings.
    from .analysis import Model, deviations, diagnostics
    from .schemas import Settings

    baseline = [{"latency_ms": bucket["latency_ms"]} for bucket in normal["series"]]
    degraded["anomalies"] = deviations(degraded["metrics"], baseline)
    degraded["diagnostics"] = diagnostics(
        degraded["metrics"], Settings().model_dump(), degraded["anomalies"]
    )

    def features(scenario: dict) -> list[dict]:
        return [
            {
                "latency_ms": bucket["latency_ms"],
                "throughput_mbps": bucket["packets"] * 1200 * 8 / 1e6,
            }
            for bucket in scenario["series"]
        ]

    # Independent normal replications keep the degraded scenario out of training.
    training = features(normal)
    for offset in range(1, math.ceil(120 / config.seconds)):
        repeat = config.model_copy(update={"seed": (config.seed + offset) % 2**32})
        training.extend(features(simulate(repeat, normal=True)))
    model = Model()
    try:
        model.fit(training, 60)
    except ValueError as error:
        degraded["model"] = {
            "source": "simulated",
            "status": "unavailable",
            "reason": str(error),
        }
    else:
        scores = [
            result for sample in features(degraded) if (result := model.infer(sample))
        ]
        degraded["model"] = {
            "source": "simulated",
            "status": "ready",
            "training_samples": model.samples,
            "scored_seconds": len(scores),
            "flagged_seconds": sum(score["anomaly"] for score in scores),
        }
    return {
        "configuration": config.model_dump(),
        "normal": normal,
        "degraded": degraded,
    }


def simulate_devices(config: DeviceRequest) -> list[dict]:
    random = Random(config.seed)
    devices = []
    for index in range(config.count):
        state = "DISCONNECTED"
        events = []
        battery = 100
        last_heartbeat = None
        for tick in range(config.ticks):
            event: dict[str, Any] = {}
            if state == "DISCONNECTED":
                state = "CONNECTING"
            elif state == "CONNECTING":
                state = "CONNECTED"
            elif (
                state in ("CONNECTED", "TRANSMITTING")
                and tick == 5 + index % 3
                and config.fault != "none"
            ):
                state = "RECOVERING"
                event["fault"] = config.fault
                if config.fault == "resource":
                    battery = max(0, battery - 25)
            elif state == "RECOVERING":
                state = "DISCONNECTED"
            elif state == "TRANSMITTING":
                state = "CONNECTED"
            elif tick % config.telemetry_interval == 0 and battery > 0:
                state = "TRANSMITTING"
                battery -= 1
                last_heartbeat = tick
                event = {
                    "temperature_c": round(random.gauss(23, 1.2), 2),
                    "heartbeat": True,
                }
            events.append(
                {"tick": tick, "state": state, "battery_percent": battery, **event}
            )
        devices.append(
            {
                "device_id": f"node-{index + 1:02}",
                "source": "simulated",
                "state": state,
                "heartbeat_tick": last_heartbeat,
                "events": events,
            }
        )
    return devices
