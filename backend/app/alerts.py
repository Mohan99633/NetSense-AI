"""Rate-limited alert policy. A model score is exploratory evidence."""

from dataclasses import dataclass

SUSTAINED_SAMPLES = 3
COOLDOWN_SECONDS = 300


@dataclass
class AlertGate:
    streak: int = 0
    last_sample: float | None = None
    last_alert: float | None = None
    active: bool = False

    def update(
        self, *, at: float, interval: float, flagged: bool, corroborated: bool
    ) -> bool:
        if self.last_sample is not None and not 0 < at - self.last_sample <= max(
            15, 3 * interval
        ):
            self.streak = 0
            self.active = False
        self.last_sample = at
        if not (flagged and corroborated):
            self.streak = 0
            self.active = False
            return False
        self.streak += 1
        if self.streak < SUSTAINED_SAMPLES or self.active:
            return False
        if self.last_alert is not None and at - self.last_alert < COOLDOWN_SECONDS:
            return False
        self.active = True
        self.last_alert = at
        return True


def corroborated(row: dict, deviations: list[dict]) -> bool:
    # Statistical deviations alone also flag beneficial changes. Require a
    # decline in metrics where increasing values represent a reliable direction.
    worse_when_higher = {"latency_ms", "loss_percent", "jitter_ms", "dns_ms"}
    worse_when_lower = {"signal_dbm", "throughput_mbps"}
    return (
        row.get("gateway_reachable") is False
        or row.get("dns_success") is False
        or row.get("connected") is False
        or any(
            (
                change["metric"] in worse_when_higher
                and change["value"] > change["median"]
            )
            or (
                change["metric"] in worse_when_lower
                and change["value"] < change["median"]
            )
            for change in deviations
        )
    )
