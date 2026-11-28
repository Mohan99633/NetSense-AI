from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class HealthWeights(Input):
    latency_ms: Annotated[int, Field(ge=1, le=95)] = 20
    loss_percent: Annotated[int, Field(ge=1, le=95)] = 25
    stability_percent: Annotated[int, Field(ge=1, le=95)] = 20
    dns_ms: Annotated[int, Field(ge=1, le=95)] = 10
    signal_dbm: Annotated[int, Field(ge=1, le=95)] = 15
    throughput_mbps: Annotated[int, Field(ge=1, le=95)] = 10

    @model_validator(mode="after")
    def total_is_a_percentage(self) -> "HealthWeights":
        if sum(self.model_dump().values()) != 100:
            raise ValueError("Health weights must add up to 100")
        return self


class SettingsPatch(Input):
    health_weights: HealthWeights | None = None
    interval_seconds: int | None = Field(None, ge=2, le=300)
    retention_days: int | None = Field(None, ge=1, le=365)
    interface: str | None = Field(None, max_length=160)
    latency_limit_ms: float | None = Field(None, ge=1, le=5000)
    dns_limit_ms: float | None = Field(None, ge=1, le=5000)
    baseline_samples: int | None = Field(None, ge=60, le=1000)
    scheduled_minutes: int | None = Field(None, ge=0, le=1440)


class Settings(Input):
    health_weights: HealthWeights = Field(default_factory=HealthWeights)
    interval_seconds: int = 5
    retention_days: int = 14
    interface: str | None = None
    latency_limit_ms: float = 120
    dns_limit_ms: float = 250
    baseline_samples: int = 120
    scheduled_minutes: int = 0


Check = Literal[
    "interface",
    "gateway",
    "dns",
    "tcp",
    "http",
    "tls",
    "reliability",
    "throughput",
    "ipv4",
    "ipv6",
    "udp_throughput",
    "dns_server",
    "service_watch",
]


def default_checks() -> list[Check]:
    return ["interface", "gateway", "dns", "tcp", "http", "tls"]


class RunRequest(Input):
    checks: list[Check] = Field(
        default_factory=default_checks,
        min_length=1,
        max_length=13,
    )
    retries: int = Field(0, ge=0, le=2)
    watch_probes: Annotated[int, Field(ge=2, le=1440)] = 6
    watch_interval_seconds: Annotated[int, Field(ge=2, le=60)] = 5


class SimulationRequest(Input):
    seed: int = Field(42, ge=0, le=2**32 - 1)
    clients: int = Field(8, ge=1, le=24)
    access_points: int = Field(2, ge=1, le=6)
    seconds: int = Field(12, ge=3, le=30)
    bandwidth_mbps: float = Field(35, ge=0.1, le=500)
    packet_rate: float = Field(12, ge=1, le=35)
    distance_m: float = Field(14, ge=1, le=200)
    path_loss_exponent: float = Field(2.3, ge=1, le=5)
    reference_signal_dbm: float = Field(-37, ge=-80, le=-20)
    access_point_capacity: int = Field(10, ge=1, le=60)
    loss: float = Field(0.08, ge=0, le=0.95)
    delay_ms: float = Field(65, ge=0, le=1000)
    jitter_ms: float = Field(14, ge=0, le=500)
    interference: float = Field(0.15, ge=0, le=0.9)
    interruption: bool = False
    dns_failure: bool = False


class DeviceRequest(Input):
    count: int = Field(4, ge=1, le=12)
    ticks: int = Field(16, ge=4, le=60)
    telemetry_interval: int = Field(3, ge=1, le=15)
    seed: int = Field(42, ge=0, le=2**32 - 1)
    fault: Literal["none", "link", "resource"] = "link"


class ChatRequest(Input):
    question: str = Field(min_length=1, max_length=500)
    provider: Literal["offline", "ollama", "gemini"] = "offline"
    external_consent: bool = False


def service_url(raw: str) -> str:
    parsed = urlsplit(raw)
    if (
        parsed.scheme not in ("http", "https")
        or not parsed.hostname
        or parsed.username
        or parsed.password
    ):
        raise ValueError(
            "NETSENSE_TEST_URL requires an HTTP(S) URL without credentials"
        )
    if parsed.fragment or parsed.query or any(ord(char) <= 32 for char in raw):
        raise ValueError(
            "NETSENSE_TEST_URL cannot include a query, fragment or whitespace"
        )
    # Reading the port validates its range and syntax.
    _ = parsed.port
    return raw
