"""Single-target diagnostics. Target policy is configured outside the browser."""

import asyncio
import ipaddress
import json
import os
import socket
import ssl
import time
from urllib.parse import urlsplit

import dns.asyncquery
import dns.exception
import dns.message
import dns.rcode
import httpx

from . import network
from .schemas import Settings, service_url
from .storage import now

CATALOG = {
    "dns_server": (
        "DNS server reachability",
        "An authorized resolver returns a matching DNS response",
    ),
    "service_watch": (
        "Service reliability watch",
        "Repeated HTTP HEAD probes return 2xx responses",
    ),
    "interface": ("Interface availability", "An active selected or default interface"),
    "gateway": ("Gateway reachability", "One ICMP reply from the default gateway"),
    "dns": ("DNS resolution", "Configured service IPv4 name resolves within threshold"),
    "tcp": (
        "TCP connection",
        "Connection to the configured service opens within 3 seconds",
    ),
    "http": ("HTTP response", "Configured service returns a 2xx status"),
    "tls": ("TLS certificate", "HTTPS handshake verifies certificate and hostname"),
    "reliability": (
        "Gateway reliability",
        "Three spaced gateway probes with no observed loss",
    ),
    "ipv4": ("IPv4 service connectivity", "A TCP connection succeeds over IPv4"),
    "ipv6": ("IPv6 service connectivity", "A TCP connection succeeds over IPv6"),
    "udp_throughput": (
        "Local iPerf3 UDP performance",
        "A two-second loopback UDP transfer completes",
    ),
    "throughput": (
        "Local iPerf3 throughput",
        "A two-second loopback TCP transfer completes",
    ),
}


class Checks:
    def __init__(self, url: str | None = None):
        raw = url if url is not None else os.getenv("NETSENSE_TEST_URL")
        self.url = service_url(raw) if raw else None
        self.service = urlsplit(self.url) if self.url else None

    async def watch(self, count, interval, progress):
        started = time.monotonic()
        executed_at = now()
        summary = {
            "planned": count,
            "observed": 0,
            "successes": 0,
            "failures": 0,
            "outages": 0,
            "recoveries": 0,
            "last_recovery_seconds": None,
            "longest_recovery_seconds": None,
            "outage_open": False,
        }
        transitions: list[dict] = []
        previous_health = None
        unavailable_since = None
        target = self.service.hostname if self.service else "Configured service"
        title, expected = CATALOG["service_watch"]

        def result(status, explanation=None):
            return dict(
                check="service_watch",
                name=title,
                status=status,
                expected=expected,
                duration_ms=round((time.monotonic() - started) * 1000, 2),
                result={**summary, "transitions": transitions.copy()},
                executed_at=executed_at,
                target=target,
                explanation=explanation,
                recommendation="Compare the timeline with the service logs."
                if summary["failures"]
                else None,
            )

        if not self.url:
            return result("SKIPPED", "NETSENSE_TEST_URL is unset")
        for index in range(count):
            if index:
                await asyncio.sleep(interval)
            try:
                async with asyncio.timeout(4):
                    code, duration = await network.http_probe(self.url, method="HEAD")
                healthy = 200 <= code < 300
            except (TimeoutError, httpx.HTTPError, OSError):
                code, duration, healthy = None, None, False
            at = time.monotonic()
            summary.update(
                last_http_status=code, last_response_ms=duration, observed=index + 1
            )
            summary["successes" if healthy else "failures"] += 1
            if healthy != previous_health:
                transitions.append(
                    {
                        "probe": index + 1,
                        "observed_at": now(),
                        "http_status": code,
                        "healthy": healthy,
                    }
                )
                previous_health = healthy
            if not healthy and unavailable_since is None:
                summary["outages"] += 1
                unavailable_since = at
            if healthy and unavailable_since is not None:
                recovery = round(at - unavailable_since, 3)
                summary.update(
                    last_recovery_seconds=recovery,
                    longest_recovery_seconds=max(
                        summary["longest_recovery_seconds"] or 0, recovery
                    ),
                )
                summary["recoveries"] += 1
                unavailable_since = None
            summary["outage_open"] = unavailable_since is not None
            progress(result("RUNNING"))
        if summary["failures"]:
            return result("FAIL", "One or more authorized service probes failed")
        return result("PASS")

    async def execute(self, name: str, settings: Settings) -> dict:
        start = time.monotonic()
        title, expected = CATALOG[name]
        output = dict(
            check=name,
            name=title,
            executed_at=now(),
            target="Local host",
            expected=expected,
            result=None,
            explanation=None,
            recommendation=None,
        )
        try:
            async with asyncio.timeout(8):
                status, result, target, explanation = await self.measure(name, settings)
            output.update(
                status=status, result=result, target=target, explanation=explanation
            )
        except ssl.SSLCertVerificationError:
            output.update(
                status="FAIL",
                target="Configured service",
                explanation="Certificate verification failed",
                failure_code="certificate_verification",
            )
        except (
            TimeoutError,
            OSError,
            httpx.HTTPError,
            dns.exception.DNSException,
        ) as error:
            target = (
                "Configured service"
                if name in ("dns", "tcp", "http", "tls", "ipv4", "ipv6")
                else "Configured resolver"
                if name == "dns_server"
                else "Local host"
            )
            output.update(
                status="FAIL",
                target=target,
                explanation=f"{type(error).__name__} during check",
            )
        except (ValueError, KeyError, TypeError):
            output.update(
                status="ERROR",
                explanation="Could not interpret the operating system or tool response",
            )
        if output["status"] != "PASS":
            output["recommendation"] = {
                "interface": "Confirm the interface is connected and selected.",
                "gateway": "Check the route and whether the gateway permits ICMP.",
                "reliability": "Repeat after checking the link and ICMP support.",
                "dns_server": "Verify the configured resolver address and UDP DNS service.",
                "dns": "Check the service name and configured resolver.",
                "throughput": "Start an authorized iPerf3 server bound to 127.0.0.1.",
                "tls": "Confirm the HTTPS scheme and the local certificate trust chain.",
            }.get(
                name,
                "Verify the configured endpoint is reachable and serving the expected protocol.",
            )
        return {**output, "duration_ms": round((time.monotonic() - start) * 1000, 2)}

    async def measure(self, name: str, settings: Settings) -> tuple:
        if name == "dns_server":
            raw = os.getenv("NETSENSE_DNS_SERVER")
            if not raw:
                return (
                    "SKIPPED",
                    None,
                    "Configured resolver",
                    "NETSENSE_DNS_SERVER is unset",
                )
            server = str(ipaddress.ip_address(raw))
            query = dns.message.make_query(".", "SOA", flags=0)
            start = time.monotonic()
            response = await dns.asyncquery.udp(query, server, timeout=2)
            return (
                "PASS",
                {
                    "response_ms": round((time.monotonic() - start) * 1000, 2),
                    "rcode": dns.rcode.to_text(response.rcode()),
                },
                server,
                None,
            )
        if name == "interface":
            route = await network.adapter.routes()
            available = network.interfaces()
            selected = settings.interface or route.get("interface")
            link = next((row for row in available if row["name"] == selected), None)
            return (
                "PASS" if link and link["up"] else "FAIL",
                {"up": link["up"] if link else None},
                selected or "Default interface",
                None if link and link["up"] else "No active selected interface",
            )
        if name in ("gateway", "reliability"):
            route = await network.adapter.routes()
            if settings.interface and route.get("interface") != settings.interface:
                return (
                    "SKIPPED",
                    None,
                    "Selected interface",
                    "The default route uses another interface",
                )
            gateway = route.get("gateway")
            if not gateway:
                return (
                    "SKIPPED",
                    None,
                    "Default gateway",
                    "No default gateway was reported",
                )
            outcomes = []
            for index in range(3 if name == "reliability" else 1):
                if index:
                    await asyncio.sleep(0.25)
                ok, latency = await network.ping(gateway)
                if ok is None:
                    return "UNSUPPORTED", None, gateway, "ICMP timing is unsupported"
                outcomes.append((ok, latency))
            loss = 100 * sum(not ok for ok, _ in outcomes) / len(outcomes)
            timings = [latency for _, latency in outcomes if latency is not None]
            return (
                "PASS" if loss == 0 else "FAIL",
                {
                    "loss_percent": round(loss, 2),
                    "latency_ms": timings,
                    "jitter_ms": (
                        sum(abs(a - b) for a, b in zip(timings, timings[1:]))
                        / (len(timings) - 1)
                    )
                    if len(timings) > 1
                    else None,
                },
                gateway,
                None
                if loss == 0
                else "One or more ICMP probes did not receive a reply",
            )
        if name in ("throughput", "udp_throughput"):
            if not network.shutil.which("iperf3"):
                return "UNSUPPORTED", None, "127.0.0.1:5201", "iPerf3 is not installed"
            udp = name == "udp_throughput"
            flags = ("-u",) if udp else ()
            raw = await network.command(
                "iperf3",
                "-c",
                "127.0.0.1",
                "-t",
                "2",
                "-b",
                "10M",
                "-J",
                *flags,
                timeout=5,
            )
            end = json.loads(raw).get("end", {}) if raw else {}
            summary = end.get("sum_received") or (end.get("sum", {}) if udp else {})
            measured = summary.get("bits_per_second")
            result = (
                {"throughput_mbps": round(measured / 1e6, 3)}
                if measured is not None
                else None
            )
            if udp and result is not None:
                result.update(
                    {
                        key: summary[key]
                        for key in ("jitter_ms", "lost_percent")
                        if key in summary
                    }
                )
            return (
                "PASS" if measured is not None else "FAIL",
                result,
                "127.0.0.1:5201",
                None if measured is not None else "No completed local transfer",
            )
        if not self.service or not self.service.hostname:
            return "SKIPPED", None, "Configured service", "NETSENSE_TEST_URL is unset"
        host = self.service.hostname
        if name == "dns":
            try:
                ipaddress.ip_address(host)
            except ValueError:
                elapsed = await network.dns_probe(host)
                return (
                    "PASS" if elapsed <= settings.dns_limit_ms else "WARNING",
                    {"dns_ms": elapsed, "threshold_ms": settings.dns_limit_ms},
                    host,
                    None
                    if elapsed <= settings.dns_limit_ms
                    else "Resolution exceeded its configured limit",
                )
            return "SKIPPED", None, host, "The configured service uses an IP literal"
        if name == "http":
            code, elapsed = await network.http_probe(self.url or "")
            return (
                "PASS" if 200 <= code < 300 else "FAIL",
                {"status_code": code, "response_ms": elapsed},
                host,
                None if 200 <= code < 300 else "Expected a 2xx response",
            )
        if name == "tls" and self.service.scheme != "https":
            return "SKIPPED", None, host, "The configured service uses HTTP"
        context = ssl.create_default_context() if name == "tls" else None
        port = self.service.port or (443 if self.service.scheme == "https" else 80)
        family = {"ipv4": socket.AF_INET, "ipv6": socket.AF_INET6}.get(
            name, socket.AF_UNSPEC
        )
        if name == "ipv6" and not socket.has_ipv6:
            return "UNSUPPORTED", None, host, "IPv6 sockets are unavailable"
        if family != socket.AF_UNSPEC:
            try:
                literal = ipaddress.ip_address(host)
            except ValueError:
                literal = None
            required_version = 6 if family == socket.AF_INET6 else 4
            if literal is not None and literal.version != required_version:
                return (
                    "SKIPPED",
                    None,
                    host,
                    "The configured IP is from a different address family",
                )
            if literal is None:
                try:
                    await asyncio.wait_for(
                        asyncio.get_running_loop().getaddrinfo(
                            host, port, family=family, type=socket.SOCK_STREAM
                        ),
                        timeout=2,
                    )
                except socket.gaierror as error:
                    no_address = {socket.EAI_NONAME}
                    for error_constant in ("EAI_NODATA", "EAI_ADDRFAMILY"):
                        if hasattr(socket, error_constant):
                            no_address.add(getattr(socket, error_constant))
                    if error.errno in no_address:
                        return (
                            "SKIPPED",
                            None,
                            host,
                            "No address for the requested family",
                        )
                    raise
        start = time.monotonic()
        async with asyncio.timeout(3):
            _, writer = await asyncio.open_connection(
                host, port, ssl=context, family=family
            )
        elapsed = round((time.monotonic() - start) * 1000, 2)
        writer.close()
        await writer.wait_closed()
        return "PASS", {"connection_ms": elapsed}, host, None
