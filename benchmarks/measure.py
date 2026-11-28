"""Run from repository root with: python -m benchmarks.measure."""

import asyncio
import json
import platform
import sys
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter, process_time

import psutil
from fastapi.testclient import TestClient

from backend.app import analysis
from backend.app.main import create_app
from backend.app.runtime import Runtime
from backend.app.storage import Store
from backend.app.testing import Checks


async def monitor_cost(directory):
    store = Store(directory)
    runtime = Runtime(store, Checks(""))
    times = []
    cpu_start = process_time()
    for _ in range(20):
        start = perf_counter()
        await runtime.sample()
        times.append((perf_counter() - start) * 1000)
        await asyncio.sleep(0.04)
    cpu_ms = (process_time() - cpu_start) * 1000
    store.close()
    return {
        "iterations": len(times),
        "median_wall_ms": round(median(times), 3),
        "max_wall_ms": round(max(times), 3),
        "mean_process_cpu_ms": round(cpu_ms / len(times), 3),
    }


def main():
    process = psutil.Process()
    with TemporaryDirectory() as workspace:
        base = Path(workspace)
        monitor = asyncio.run(monitor_cost(base / "monitor"))
        with TestClient(
            create_app(base / "api", Checks("")), base_url="http://localhost"
        ) as client:
            latencies = []
            for _ in range(30):
                start = perf_counter()
                response = client.get("/api/v1/health")
                assert response.is_success
                latencies.append((perf_counter() - start) * 1000)
            rss = process.memory_info().rss / 1024**2
    result = {
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "cases": {
            "api_in_process": {
                "requests": len(latencies),
                "median_ms": round(median(latencies), 3),
                "p95_ms": round(sorted(latencies)[28], 3),
            },
            "process_rss_mib_before_model_training": round(rss, 1),
            "monitor_cycle": monitor,
            "synthetic_evaluation": analysis.evaluate(),
        },
    }
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
