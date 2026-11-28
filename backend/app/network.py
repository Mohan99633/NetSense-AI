"""Read local interface/link data and perform bounded operator-configured checks."""

import asyncio
import ipaddress
import json
import platform
import re
import shutil
import socket
import time
from pathlib import Path
from typing import Any, Protocol

import dns.asyncresolver
import dns.exception
import httpx
import psutil


async def command_output(*args: str, timeout: float = 3) -> tuple[int, str] | None:
    if not shutil.which(args[0]):
        return None
    try:
        process = await asyncio.create_subprocess_exec(
            *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT
        )
    except OSError:
        return None
    try:
        async with asyncio.timeout(timeout):
            output, _ = await process.communicate()
        return process.returncode or 0, output.decode(errors="replace")
    except TimeoutError:
        return None
    finally:
        if process.returncode is None:
            try:
                process.kill()
            except ProcessLookupError:
                pass
            await process.communicate()


async def command(*args: str, timeout: float = 3) -> str | None:
    result = await command_output(*args, timeout=timeout)
    return result[1] if result and result[0] == 0 else None


def channel(frequency: int | None) -> int | None:
    if frequency == 2484:
        return 14
    if frequency and 2412 <= frequency <= 2472:
        return (frequency - 2407) // 5
    if frequency and 5005 <= frequency <= 5895:
        return (frequency - 5000) // 5
    if frequency and 5955 <= frequency <= 7115:
        return (frequency - 5950) // 5
    return None


def channel_neighbors(bssid: str, networks: list[dict]) -> dict | None:
    by_id = {row["bssid"].lower(): row for row in networks if row.get("bssid")}
    current = by_id.get(bssid.lower())
    if not current or current.get("channel") is None:
        return None

    def band(row):
        frequency = row.get("frequency_mhz")
        if frequency is not None:
            return (
                "2.4 GHz"
                if frequency < 3000
                else "5 GHz"
                if frequency < 5950
                else "6 GHz"
            )
        return row.get("band")

    selected = band(current)
    if not selected:
        return None
    adjacent = 4 if selected == "2.4 GHz" else 0
    return {
        "band": selected,
        "channel": current["channel"],
        "other_visible_bss": sum(
            key != bssid.lower()
            and band(row) == selected
            and row.get("channel") is not None
            and abs(row["channel"] - current["channel"]) <= adjacent
            for key, row in by_id.items()
        ),
    }


def fields(raw: str) -> dict[str, str]:
    return {
        k.strip().lower(): v.strip()
        for line in raw.splitlines()
        if ":" in line
        for k, v in [line.split(":", 1)]
    }


def number(value: str | None) -> float | None:
    found = re.search(r"-?\d+(?:\.\d+)?", value or "")
    return float(found.group()) if found else None


class Linux:
    async def routes(self) -> dict:
        raw = await command("ip", "-j", "route", "show", "default")
        routes = json.loads(raw) if raw else []
        route: dict = min(routes, key=lambda item: item.get("metric", 0), default={})
        dns_servers = []
        try:
            for line in Path("/etc/resolv.conf").read_text().splitlines():
                parts = line.split()
                if len(parts) > 1 and parts[0] == "nameserver":
                    dns_servers.append(parts[1])
        except OSError:
            pass
        return {
            "gateway": route.get("gateway"),
            "interface": route.get("dev"),
            "dns": dns_servers,
        }

    async def wifi(self) -> dict:
        names = Path("/sys/class/net")
        wireless = (
            [item.name for item in names.iterdir() if (item / "wireless").exists()]
            if names.exists()
            else []
        )
        if not wireless or not shutil.which("iw"):
            return {
                "status": "unavailable",
                "reason": "A visible wireless interface and iw are required",
            }
        for name in wireless:
            raw = await command("iw", "dev", name, "link")
            if not raw or not raw.startswith("Connected to "):
                continue
            data = fields(raw)
            frequency = number(data.get("freq"))
            return {
                "status": "available",
                "interface": name,
                "ssid": data.get("ssid"),
                "bssid": raw.split()[2],
                "frequency_mhz": frequency,
                "channel": channel(int(frequency)) if frequency is not None else None,
                "signal_dbm": number(data.get("signal")),
                "link_mbps": number(data.get("tx bitrate")),
            }
        return {
            "status": "unavailable",
            "reason": "No connected wireless link reported by iw",
        }

    async def nearby(self) -> dict:
        if not shutil.which("nmcli"):
            return {
                "status": "unsupported",
                "reason": "NetworkManager CLI is required for cached Wi-Fi results",
                "networks": [],
            }
        raw = await command(
            "nmcli",
            "-t",
            "-f",
            "SSID,BSSID,CHAN,FREQ,SIGNAL,SECURITY",
            "device",
            "wifi",
            "list",
            "--rescan",
            "no",
        )
        if raw is None:
            return {
                "status": "unavailable",
                "reason": "NetworkManager did not return cached Wi-Fi results",
                "networks": [],
            }
        networks = []
        for line in raw.splitlines():
            parts = [
                re.sub(r"\\(.)", r"\1", item) for item in re.split(r"(?<!\\):", line)
            ]
            if len(parts) != 6:
                continue
            ssid, bssid, chan, freq, signal, security = parts
            networks.append(
                {
                    "ssid": ssid,
                    "bssid": bssid,
                    "channel": number(chan),
                    "frequency_mhz": number(freq),
                    "signal_percent": number(signal),
                    "security": security,
                }
            )
        return {"status": "available", "networks": networks, "source": "live"}


WINDOWS_ROUTES = """
$r = Get-NetRoute -DestinationPrefix '0.0.0.0/0' -ErrorAction SilentlyContinue |
    Sort-Object -Property @{Expression={$_.RouteMetric + $_.InterfaceMetric}} | Select-Object -First 1
if ($r) {
    $dns = @(Get-DnsClientServerAddress -InterfaceIndex $r.InterfaceIndex |
        ForEach-Object {$_.ServerAddresses})
    @{gateway=$r.NextHop; interface=$r.InterfaceAlias; dns=$dns} | ConvertTo-Json -Compress
}
"""


def windows_bss(raw: str) -> dict:
    """Parse English netsh BSS blocks without guessing a band from channel alone."""
    networks = []
    ssid = authentication = encryption = ""
    ap: dict | None = None
    for line in raw.splitlines():
        key, separator, value = line.strip().partition(":")
        key, value = key.strip().lower(), value.strip()
        if not separator:
            continue
        if re.fullmatch(r"ssid \d+", key):
            ssid, authentication, encryption, ap = value, "", "", None
        elif key == "authentication":
            authentication = value
        elif key == "encryption":
            encryption = value
        elif re.fullmatch(r"bssid \d+", key):
            ap = None
            if re.fullmatch(r"(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}", value):
                ap = {
                    "ssid": ssid,
                    "bssid": value,
                    "frequency_mhz": None,
                    "channel": None,
                    "signal_percent": None,
                    "security": " / ".join(filter(None, (authentication, encryption))),
                }
                networks.append(ap)
        elif ap is not None and key in ("signal", "channel"):
            ap["signal_percent" if key == "signal" else "channel"] = number(value)
        elif (
            ap is not None and key == "band" and value in ("2.4 GHz", "5 GHz", "6 GHz")
        ):
            ap["band"] = value
    if networks or re.search(r"there are 0 networks", raw, re.I):
        return {"status": "available", "source": "live", "networks": networks}
    return {
        "status": "unavailable",
        "networks": [],
        "reason": "No readable BSS list from netsh. Check WLAN availability, Windows location permission and output language.",
    }


class Windows:
    async def routes(self) -> dict:
        raw = await command(
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            WINDOWS_ROUTES,
        )
        return (
            json.loads(raw) if raw else {"gateway": None, "interface": None, "dns": []}
        )

    async def wifi(self) -> dict:
        raw = await command("netsh", "wlan", "show", "interfaces")
        data = fields(raw or "")
        if not data.get("ssid"):
            return {
                "status": "unavailable",
                "reason": "No connected Wi-Fi details from netsh; locale and location permissions may apply",
            }
        return {
            "status": "available",
            "interface": data.get("name"),
            "ssid": data["ssid"],
            "bssid": data.get("ap bssid", data.get("bssid")),
            "channel": number(data.get("channel")),
            "signal_percent": number(data.get("signal")),
            "link_mbps": number(data.get("transmit rate (mbps)")),
            "standard": data.get("radio type"),
            "authentication": data.get("authentication"),
            "encryption": data.get("cipher"),
        }

    async def nearby(self) -> dict:
        raw = await command("netsh", "wlan", "show", "networks", "mode=bssid")
        return windows_bss(raw or "")


class Generic:
    async def routes(self) -> dict:
        return {"gateway": None, "interface": None, "dns": []}

    async def wifi(self) -> dict:
        return {
            "status": "unsupported",
            "reason": "Native wireless support requires Linux or Windows",
        }

    async def nearby(self) -> dict:
        return {
            "status": "unsupported",
            "reason": "Native Wi-Fi discovery is unavailable on this platform",
            "networks": [],
        }


class PlatformAdapter(Protocol):
    async def routes(self) -> dict: ...
    async def wifi(self) -> dict: ...
    async def nearby(self) -> dict: ...


platform_adapters: dict[str, type[PlatformAdapter]] = {
    "Linux": Linux,
    "Windows": Windows,
}
adapter = platform_adapters.get(platform.system(), Generic)()


def interfaces() -> list[dict]:
    stats = psutil.net_if_stats()
    counters = psutil.net_io_counters(pernic=True, nowrap=False)
    result = []
    for name, entries in psutil.net_if_addrs().items():
        status = stats.get(name)
        counter = counters.get(name)
        addresses = [
            {
                "family": "IPv4" if a.family == socket.AF_INET else "IPv6",
                "address": a.address,
                "netmask": a.netmask,
            }
            for a in entries
            if a.family in (socket.AF_INET, socket.AF_INET6)
        ]
        result.append(
            {
                "name": name,
                "up": status.isup if status else None,
                "type": "loopback"
                if any(a["address"].startswith("127.") for a in addresses)
                else "interface",
                "speed_mbps": status.speed if status and status.speed > 0 else None,
                "addresses": addresses,
                "counters": counter._asdict() if counter else None,
            }
        )
    return result


def rates(
    previous: tuple[str, float, dict] | None, current: tuple[str, float, dict]
) -> dict[str, float | None]:
    name, timestamp, counter = current
    elapsed = timestamp - previous[1] if previous and previous[0] == name else 0
    values: dict[str, float | None] = {}
    for field, label in (
        ("bytes_recv", "download_mbps"),
        ("bytes_sent", "upload_mbps"),
    ):
        delta = counter[field] - previous[2][field] if previous and elapsed > 0 else -1
        values[label] = (
            round(delta * 8 / elapsed / 1e6, 6) if elapsed > 0 and delta >= 0 else None
        )
    return values


async def ping(host: str, *, ipv6: bool = False) -> tuple[bool | None, float | None]:
    if not shutil.which("ping"):
        return None, None
    address = ipaddress.ip_address(host.split("%")[0])
    if (address.version == 6) != ipv6:
        return None, None
    flags = (
        ("-n", "1", "-w", "1000")
        if platform.system() == "Windows"
        else ("-n", "-c", "1", "-W", "1")
    )
    result = await command_output("ping", *flags, str(address), timeout=2)
    if result is None:
        return None, None
    code, raw = result
    if code == 1 or re.search(
        r"destination .*unreachable|request timed out", raw, re.I
    ):
        return False, None
    if code != 0:
        return None, None
    match = re.search(r"time=\s*(\d+(?:[.,]\d+)?)\s*ms", raw, re.I)
    if match:
        return True, float(match[1].replace(",", "."))
    return (True, None) if re.search(r"time<\s*1\s*ms", raw, re.I) else (None, None)


async def dns_probe(name: str) -> float:
    start = time.monotonic()
    resolver = dns.asyncresolver.Resolver()
    await resolver.resolve(name, "A", lifetime=2, search=False)
    return round((time.monotonic() - start) * 1000, 2)


async def http_probe(url: str, *, method: str = "GET") -> tuple[int, float]:
    start = time.monotonic()
    async with httpx.AsyncClient(
        timeout=3, follow_redirects=False, trust_env=False
    ) as client:
        async with client.stream(method, url) as response:
            return response.status_code, round((time.monotonic() - start) * 1000, 2)


def capabilities() -> dict[str, Any]:
    return {
        "platform": platform.system(),
        "interface_counters": True,
        "tools": {
            name: bool(shutil.which(name))
            for name in ("ip", "iw", "nmcli", "ping", "netsh", "iperf3")
        },
        "wifi_scan_mode": "OS cache only",
        "source": "live",
    }
