"""Opt-in software integrations for simulated experiments only."""

import json
import os
import shutil

from fastapi import HTTPException

from . import network
from .schemas import SimulationRequest

TOPIC = "netsense/simulated/devices"


def capabilities() -> dict:
    return {
        "ns3": bool(shutil.which("netsense-ns3-wifi")),
        "mqtt": os.getenv("NETSENSE_MQTT") == "1"
        and bool(shutil.which("mosquitto_pub")),
    }


async def wifi_reference(config: SimulationRequest) -> dict:
    if not capabilities()["ns3"]:
        raise HTTPException(
            409, "Build the optional ns-3 reference program and add it to PATH"
        )
    result = await network.command(
        "netsense-ns3-wifi",
        f"--clients={config.clients}",
        f"--seconds={config.seconds}",
        f"--distance={config.distance_m}",
        f"--rate={config.packet_rate}",
        f"--seed={config.seed}",
        timeout=60,
    )
    if result is None:
        raise HTTPException(
            503, "The local ns-3 experiment failed or exceeded 60 seconds"
        )
    values = json.loads(result)
    return {
        "engine": "ns-3",
        "source": "simulated",
        "clients": config.clients,
        "seconds": config.seconds,
        "distance_m": config.distance_m,
        "packet_rate": config.packet_rate,
        "seed": config.seed,
        **{key: values[key] for key in ("tx_bytes", "rx_bytes", "goodput_mbps")},
    }


async def publish_devices(saved: dict | None) -> dict:
    if not capabilities()["mqtt"]:
        raise HTTPException(
            409, "Enable NETSENSE_MQTT and install the Mosquitto publisher"
        )
    if not saved or not saved.get("devices"):
        raise HTTPException(409, "Simulate a device scenario first")
    messages = []
    for device in saved["devices"]:
        heartbeat = next(
            (event for event in reversed(device["events"]) if event.get("heartbeat")),
            None,
        )
        if heartbeat:
            messages.append({"device_id": device["device_id"], "heartbeat": heartbeat})
    if not messages:
        raise HTTPException(409, "The device scenario contains no heartbeats")
    body = json.dumps(
        {"source": "simulated", "devices": messages}, separators=(",", ":")
    )
    delivered = await network.command(
        "mosquitto_pub",
        "-h",
        "127.0.0.1",
        "-p",
        "1883",
        "-q",
        "1",
        "-t",
        TOPIC,
        "-m",
        body,
        timeout=4,
    )
    if delivered is None:
        raise HTTPException(
            503, "No MQTT publish acknowledgement from the local broker"
        )
    return {"source": "simulated", "topic": TOPIC, "devices": len(messages)}
