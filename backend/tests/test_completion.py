import time

import dns.message
import pytest
from fastapi.testclient import TestClient

from backend.app import analysis, network
from backend.app.main import create_app
from backend.app.schemas import Settings
from backend.app.testing import Checks


def test_windows_nearby_multiple_radios_and_hidden_ssid():
    raw = """SSID 1 : Lab: guest
    Authentication : WPA3-Personal
    Encryption : CCMP
    BSSID 1 : a0:12:34:56:78:90
      Signal : 85%
      Band : 6 GHz
      Channel : 5
    BSSID 2 : a0:12:34:56:78:91
      Channel : 1
    SSID 2 :
    BSSID 1 : a0:12:34:56:78:92
    """
    first, second, third = network.windows_bss(raw)["networks"]
    assert (first["ssid"], first["band"], first["channel"]) == (
        "Lab: guest",
        "6 GHz",
        5,
    )
    assert first["security"] == "WPA3-Personal / CCMP" and first["signal_percent"] == 85
    assert "band" not in second and third["ssid"] == "" and not third["security"]
    assert (
        network.windows_bss("There are 0 networks currently visible.")["networks"] == []
    )


@pytest.mark.asyncio
async def test_resolver_answer_and_ping_permission(monkeypatch):
    async def reply(query, server, timeout):
        assert server == "127.0.0.1" and not query.flags
        return dns.message.make_response(query)

    monkeypatch.setenv("NETSENSE_DNS_SERVER", "127.0.0.1")
    monkeypatch.setattr("dns.asyncquery.udp", reply)
    checks = Checks("")
    assert (await checks.execute("dns_server", Settings()))["result"][
        "rcode"
    ] == "NOERROR"
    monkeypatch.delenv("NETSENSE_DNS_SERVER")
    assert (await checks.execute("dns_server", Settings()))["status"] == "SKIPPED"

    async def denied(*args, **kwargs):
        return 2, "Operation not permitted"

    monkeypatch.setattr(network.shutil, "which", lambda _: "/ping")
    monkeypatch.setattr(network, "command_output", denied)
    assert await network.ping("127.0.0.1") == (None, None)


@pytest.mark.asyncio
async def test_watch_measures_recovery(monkeypatch):
    responses = iter([204, 503, 503, 204])

    async def probe(*args, **kwargs):
        return next(responses), 0.5

    monkeypatch.setattr(network, "http_probe", probe)
    samples = []
    result = await Checks("http://127.0.0.1").watch(4, 0, samples.append)
    assert result["status"] == "FAIL"
    final = result["result"]
    assert [item["result"]["observed"] for item in samples] == [1, 2, 3, 4]
    assert (
        final["successes"],
        final["failures"],
        final["outages"],
        final["recoveries"],
    ) == (2, 2, 1, 1)
    assert final["last_recovery_seconds"] >= 0 and not final["outage_open"]
    assert (await Checks("").watch(2, 2, samples.append))["status"] == "SKIPPED"


def test_cancel_watch_preserves_observations(tmp_path, monkeypatch):
    async def probe(*args, **kwargs):
        return 204, 0.2

    monkeypatch.setattr(network, "http_probe", probe)
    with TestClient(
        create_app(tmp_path, Checks("http://127.0.0.1")), base_url="http://localhost"
    ) as c:
        started = c.post(
            "/api/v1/tests/run",
            json={"checks": ["service_watch"], "watch_interval_seconds": 60},
        )
        path = "/api/v1/tests/runs/" + started.json()["id"]
        for _ in range(50):
            if c.get(path).json().get("current"):
                break
            time.sleep(0.02)
        stopped = c.post(path + "/cancel", json={}).json()["results"][0]
        assert stopped["status"] == "CANCELLED" and stopped["result"]["observed"] == 1


def test_job_cancellation_conflict_and_reuse(tmp_path):
    with TestClient(create_app(tmp_path, Checks("")), base_url="http://localhost") as c:
        started = c.post("/api/v1/ml/evaluate?background=true", json={})
        assert started.status_code == 202
        path = started.headers["location"]
        assert c.post("/api/v1/ml/train?background=true", json={}).status_code == 409
        assert c.post(path + "/cancel", json={}).json()["status"] == "CANCELLED"
        assert c.get(path).json()["status"] == "CANCELLED"
        assert c.post(path + "/cancel", json={}).json()["status"] == "CANCELLED"
        assert c.get("/api/v1/jobs/missing").status_code == 404
        next_job = c.post("/api/v1/simulations?background=true", json={"seed": 8})
        path = next_job.headers["location"]
        for _ in range(200):
            row = c.get(path).json()
            if row["status"] != "RUNNING":
                break
            time.sleep(0.05)
        assert row["status"] == "PASS" and row["result"]["source"] == "simulated"


def test_application_error_evidence():
    findings = analysis.diagnostics(
        {"service": {"reachable": True, "http_status": 503}, "interruptions": 2},
        Settings().model_dump(),
        [],
    )
    assert {item["code"] for item in findings} == {"unstable-link", "service-response"}


@pytest.mark.asyncio
async def test_optional_integrations_skip_and_publish_only_simulated_data(monkeypatch):
    import json
    from fastapi import HTTPException
    from backend.app import extensions
    from backend.app.schemas import SimulationRequest

    monkeypatch.setattr(
        extensions, "capabilities", lambda: {"ns3": False, "mqtt": False}
    )
    with pytest.raises(HTTPException, match="ns-3"):
        await extensions.wifi_reference(SimulationRequest())
    with pytest.raises(HTTPException, match="Mosquitto"):
        await extensions.publish_devices({})
    monkeypatch.setattr(extensions, "capabilities", lambda: {"ns3": True, "mqtt": True})
    with pytest.raises(HTTPException, match="scenario"):
        await extensions.publish_devices(None)
    with pytest.raises(HTTPException, match="heartbeats"):
        await extensions.publish_devices({"devices": [{"events": []}]})

    async def publish(*args, **kwargs):
        body = json.loads(args[-1])
        assert args[2] == "127.0.0.1" and body["source"] == "simulated"
        assert len(body["devices"]) == 1 and "secret" not in str(body)
        return ""

    monkeypatch.setattr(network, "command", publish)
    saved = {
        "secret": "ignored",
        "devices": [
            {"device_id": "node-01", "events": [{"tick": 3, "heartbeat": True}]}
        ],
    }
    assert (await extensions.publish_devices(saved))["devices"] == 1

    async def unavailable(*args, **kwargs):
        return None

    monkeypatch.setattr(network, "command", unavailable)
    with pytest.raises(HTTPException, match="acknowledgement"):
        await extensions.publish_devices(saved)
    with pytest.raises(HTTPException, match="failed"):
        await extensions.wifi_reference(SimulationRequest())


@pytest.mark.asyncio
async def test_dns_probe_accepts_a_matching_loopback_response(monkeypatch):
    import asyncio
    import dns.asyncquery
    import dns.flags
    import dns.rcode

    class Resolver(asyncio.DatagramProtocol):
        def connection_made(self, transport):
            self.transport = transport

        def datagram_received(self, wire, address):
            response = dns.message.make_response(dns.message.from_wire(wire))
            response.set_rcode(dns.rcode.REFUSED)
            self.transport.sendto(response.to_wire(), address)

    loop = asyncio.get_running_loop()
    transport, _ = await loop.create_datagram_endpoint(
        Resolver, local_addr=("127.0.0.1", 0)
    )
    port = transport.get_extra_info("sockname")[1]
    udp = dns.asyncquery.udp

    async def local_port(query, server, timeout):
        return await udp(query, server, port=port, timeout=timeout)

    try:
        monkeypatch.setenv("NETSENSE_DNS_SERVER", "127.0.0.1")
        monkeypatch.setattr(dns.asyncquery, "udp", local_port)
        row = await Checks("").execute("dns_server", Settings())
        assert row["status"] == "PASS" and row["result"]["rcode"] == "REFUSED"
    finally:
        transport.close()


def test_crowding_uses_same_band_and_counts_other_bss_once():
    aps = [
        {"channel": 5, "band": "2.4 GHz", "bssid": value}
        for value in ("A", "b", "B", "c", "d")
    ]
    aps.append({"channel": 5, "band": "6 GHz", "bssid": "e"})
    counts = network.channel_neighbors("a", aps)
    assert counts == {"band": "2.4 GHz", "channel": 5, "other_visible_bss": 3}
    finding = analysis.diagnostics(
        {"channel_neighbors": counts}, Settings().model_dump(), []
    )[0]
    assert finding["code"] == "channel-overlap" and finding["confidence"] == "Low"
    assert network.channel_neighbors("missing", aps) is None
