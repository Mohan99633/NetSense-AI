"""NetSense local API and production SPA host."""

import asyncio
import csv
import html
import io
import json
import logging
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from fastapi import (
    FastAPI,
    HTTPException,
    Query,
    Request,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.responses import FileResponse, JSONResponse, Response
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.staticfiles import StaticFiles

from . import analysis, extensions, network, simulation
from .compute import calculate
from .runtime import Runtime
from .schemas import (
    ChatRequest,
    DeviceRequest,
    RunRequest,
    Settings,
    SettingsPatch,
    SimulationRequest,
)
from .storage import DATA, ROOT, Store
from .testing import CATALOG, Checks
from .workflows import launch_suite, router as workflow_router

PREFIX = "/api/v1"
FRONTEND = ROOT / "frontend" / "dist"
LOCAL_HOSTS = ("localhost", "127.0.0.1", "[::1]")


def local_origin(value: str | None) -> bool:
    if value is None:
        return True
    try:
        origin = urlsplit(value)
    except ValueError:
        return False
    return origin.scheme in ("http", "https") and origin.hostname in (
        "localhost",
        "127.0.0.1",
        "::1",
    )


def require(record: dict | None) -> dict:
    if record is None:
        raise HTTPException(404, "Record not found")
    return record


def create_app(directory: Path = DATA, checks: Checks | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        rt = Runtime(Store(directory), checks or Checks())
        app.state.runtime = rt
        snapshot = rt.store.get("model", "active-model")
        if snapshot:
            try:
                rt.model = await asyncio.to_thread(analysis.Model.restore, snapshot)
            except (KeyError, ValueError, TypeError):
                logging.getLogger(__name__).warning("Saved model requires retraining")
        for row in rt.store.list("test", limit=1000):
            if row["status"] == "RUNNING":
                partial = row.pop("current", None)
                if partial:
                    row["results"].append(
                        {
                            **partial,
                            "status": "ERROR",
                            "explanation": "The server stopped before the watch completed",
                        }
                    )
                rt.store.write(
                    "test",
                    {
                        **row,
                        "status": "ERROR",
                        "error": "Previous application shutdown",
                    },
                    key=row["id"],
                )
        monitoring = asyncio.create_task(rt.monitor())
        try:
            yield
        finally:
            monitoring.cancel()
            await asyncio.gather(monitoring, return_exceptions=True)
            active = list(rt.tasks.values())
            for task in active:
                if not task.cancelling():
                    task.cancel()
            await asyncio.gather(*active, return_exceptions=True)
            await rt.jobs.close()
            rt.store.close()

    app = FastAPI(title="NetSense AI", version="0.2.0", lifespan=lifespan)
    app.add_middleware(
        TrustedHostMiddleware, allowed_hosts=[*LOCAL_HOSTS, "testserver"]
    )
    budget = [time.monotonic(), 0]
    nearby_lock = asyncio.Lock()
    cached_nearby: tuple[float, dict] | None = None

    def runtime() -> Runtime:
        return app.state.runtime

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        if request.url.path.startswith("/api/"):
            if not local_origin(request.headers.get("origin")):
                return JSONResponse(
                    {"detail": "A local browser origin is required"}, status_code=403
                )
            if request.method in ("POST", "PATCH"):
                if (
                    request.headers.get("content-type", "").split(";", 1)[0]
                    != "application/json"
                ):
                    return JSONResponse(
                        {"detail": "Content-Type application/json is required"},
                        status_code=415,
                    )
                if (
                    request.headers.get("transfer-encoding")
                    or not request.headers.get("content-length", "").isdigit()
                ):
                    return JSONResponse(
                        {"detail": "A valid Content-Length is required"},
                        status_code=411,
                    )
                if (
                    len(request.headers["content-length"]) > 5
                    or int(request.headers["content-length"]) > 16384
                ):
                    return JSONResponse(
                        {"detail": "Request body exceeds 16 KiB"}, status_code=413
                    )
            clock = time.monotonic()
            if clock - budget[0] >= 1:
                budget[:] = [clock, 0]
            budget[1] += 1
            if budget[1] > 45:
                return JSONResponse(
                    {"detail": "Local API rate limit exceeded"}, status_code=429
                )
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    @app.get(PREFIX + "/health")
    async def health():
        return {"status": "ok", "monitor": runtime().status, "storage": "SQLite WAL"}

    @app.get(PREFIX + "/system/capabilities")
    async def capabilities():
        return {
            **network.capabilities(),
            "extensions": extensions.capabilities(),
            "authorized_service_configured": runtime().checks.url is not None,
        }

    @app.get(PREFIX + "/network/interfaces")
    async def interfaces():
        return network.interfaces()

    @app.get(PREFIX + "/network/status")
    @app.get(PREFIX + "/network/metrics")
    async def latest():
        return {"measurement": runtime().latest, "monitor": runtime().status}

    @app.get(PREFIX + "/network/history")
    async def history(
        limit: int = Query(120, ge=1, le=1500),
        bucket_seconds: int = Query(0, ge=0, le=86400),
    ):
        rows = runtime().store.list("metric", limit=limit)
        if not bucket_seconds:
            return list(reversed(rows))
        from datetime import datetime

        buckets: dict[tuple, list] = {}
        for row in reversed(rows):
            start = (
                int(datetime.fromisoformat(row["timestamp"]).timestamp())
                // bucket_seconds
            ) * bucket_seconds
            buckets.setdefault((start, row["interface"]), []).append(row)
        result = []
        keys = (
            "latency_ms",
            "loss_percent",
            "download_mbps",
            "upload_mbps",
            "dns_ms",
            "signal_dbm",
        )
        for (start, interface), group in buckets.items():
            averages = {}
            for key in keys:
                values = [row[key] for row in group if row.get(key) is not None]
                averages[key] = round(sum(values) / len(values), 4) if values else None
            result.append(
                {
                    "bucket_start_unix": start,
                    "interface": interface,
                    "samples": len(group),
                    "source": "live",
                    "historical": True,
                    **averages,
                }
            )
        return result

    @app.websocket("/ws/v1/metrics")
    async def metrics_socket(socket: WebSocket):
        rt = runtime()
        if not local_origin(socket.headers.get("origin")) or len(rt.listeners) >= 16:
            await socket.close(code=1008)
            return
        await socket.accept()
        queue: asyncio.Queue = asyncio.Queue(maxsize=1)
        rt.listeners.add(queue)
        receiver = asyncio.create_task(socket.receive())
        pending: asyncio.Task | None = None
        try:
            if rt.latest:
                await socket.send_json({"measurement": rt.latest, "monitor": rt.status})
            while True:
                pending = asyncio.create_task(queue.get())
                done, _ = await asyncio.wait(
                    (receiver, pending), timeout=10, return_when=asyncio.FIRST_COMPLETED
                )
                if receiver in done:
                    break
                if pending in done:
                    await socket.send_json(
                        {"measurement": pending.result(), "monitor": rt.status}
                    )
                else:
                    pending.cancel()
                    await asyncio.gather(pending, return_exceptions=True)
                    await socket.send_json({"monitor": rt.status})
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            rt.listeners.discard(queue)
            tasks = [task for task in (receiver, pending) if task is not None]
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    async def nearby():
        nonlocal cached_nearby
        async with nearby_lock:
            if not cached_nearby or time.monotonic() - cached_nearby[0] >= 20:
                observed = await network.adapter.nearby()
                if observed.get("status") == "available":
                    scan = runtime().store.write("wifi_scan", observed)
                    observed = {**observed, "observed_at": scan["timestamp"]}
                cached_nearby = time.monotonic(), observed
            return cached_nearby[1]

    @app.get(PREFIX + "/wifi/networks")
    async def wifi():
        result = await nearby()
        latest_row = runtime().latest or {}
        return {**result, "connected": latest_row.get("wifi")}

    @app.get(PREFIX + "/wifi/channels")
    async def channels():
        rows = (await nearby())["networks"]
        counts: dict[tuple[str, int], int] = {}
        for row in rows:
            frequency, ch = row["frequency_mhz"], row["channel"]
            if ch is None or (frequency is None and not row.get("band")):
                continue
            band = row.get("band") or (
                "2.4 GHz"
                if frequency < 3000
                else "5 GHz"
                if frequency < 5950
                else "6 GHz"
            )
            key = (band, int(ch))
            counts[key] = counts.get(key, 0) + 1
        scores = {
            candidate: sum(
                count
                for (band, ch), count in counts.items()
                if band == "2.4 GHz" and abs(ch - candidate) < 5
            )
            for candidate in (1, 6, 11)
        }
        recommendation = None
        if any(band == "2.4 GHz" for band, _ in counts):
            best = min(scores.values())
            recommendation = {
                "candidates": [key for key, value in scores.items() if value == best],
                "overlap_counts": scores,
                "basis": "Visible 2.4 GHz BSSs within four channel numbers. Verify local regulations and router support.",
            }
        return {
            "basis": "Visible access point count from OS cache",
            "recommendation": recommendation,
            "channels": [
                {"band": band, "channel": ch, "visible": count}
                for (band, ch), count in sorted(counts.items())
            ],
        }

    @app.get(PREFIX + "/tests")
    async def tests():
        return [
            {"id": key, "name": value[0], "expected": value[1]}
            for key, value in CATALOG.items()
        ]

    @app.get(PREFIX + "/tests/runs")
    async def runs():
        return runtime().store.list("test")

    @app.post(PREFIX + "/tests/run", status_code=202)
    async def run_tests(request: RunRequest):
        return launch_suite(runtime(), request)

    @app.get(PREFIX + "/tests/runs/{key}")
    async def get_run(key: str):
        return require(runtime().store.get("test", key))

    @app.post(PREFIX + "/tests/runs/{key}/cancel")
    async def cancel(key: str):
        rt = runtime()
        row = require(rt.store.get("test", key))
        if task := rt.tasks.get(key):
            if not task.cancelling():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            row = require(rt.store.get("test", key))
        return row

    @app.get(PREFIX + "/diagnostics")
    async def diagnostics():
        return {
            "active": (runtime().latest or {}).get("diagnostics", []),
            "history": runtime().store.list("diagnostic"),
            "events": runtime().store.list("event"),
        }

    @app.get(PREFIX + "/anomalies")
    async def anomalies():
        row = runtime().latest or {}
        return {"statistical": row.get("anomalies", []), "model": row.get("model")}

    @app.get(PREFIX + "/ml/status")
    async def model_status():
        rt = runtime()
        return {
            "version": rt.model.version,
            "samples": rt.model.samples,
            "features": rt.model.columns,
            "state": "Training"
            if rt.jobs.busy("model")
            else "Ready"
            if rt.model.version
            else "Collecting baseline",
            "minimum_samples": rt.settings.baseline_samples,
            "interface": rt.model.training_interface,
        }

    @app.get(PREFIX + "/jobs/{key}")
    async def job(key: str):
        return runtime().jobs.get(key)

    @app.post(PREFIX + "/jobs/{key}/cancel")
    async def cancel_job(key: str):
        return await runtime().jobs.cancel(key)

    @app.post(PREFIX + "/ml/train")
    async def train(background: bool = False):
        rt = runtime()

        async def operation():
            current = (rt.latest or {}).get("interface")
            if not current:
                raise HTTPException(409, "An observed interface is required")
            rows = [
                row
                for row in reversed(rt.store.list("metric", limit=1500))
                if row["interface"] == current
            ]
            minimum = rt.settings.baseline_samples
            candidate = await calculate("train", rows, minimum, current)
            rt.store.write(
                "model", candidate.snapshot(rows, minimum), key="active-model"
            )
            rt.model = candidate
            return {**await model_status(), "state": "Ready"}

        return await rt.jobs.submit("model", operation, background)

    @app.post(PREFIX + "/ml/evaluate")
    async def evaluate(background: bool = False):
        async def operation():
            return await calculate("evaluate")

        return await runtime().jobs.submit("model", operation, background)

    @app.post(PREFIX + "/simulations", status_code=201)
    async def simulate(request: SimulationRequest, background: bool = False):
        rt = runtime()

        async def operation():
            result = await calculate("simulate", request.model_dump())
            return rt.store.write("simulation", result, source="simulated")

        return await rt.jobs.submit("simulation", operation, background)

    @app.get(PREFIX + "/simulations")
    async def simulations():
        return runtime().store.list("simulation", source="simulated", limit=5)

    @app.post(PREFIX + "/simulations/ns3")
    async def ns3(request: SimulationRequest, background: bool = False):
        rt = runtime()

        async def operation():
            result = await extensions.wifi_reference(request)
            return rt.store.write("ns3", result, source="simulated")

        return await rt.jobs.submit("simulation", operation, background)

    @app.post(PREFIX + "/devices/publish")
    async def publish():
        return await extensions.publish_devices(
            runtime().store.get("device", "devices")
        )

    @app.get(PREFIX + "/simulations/{key}")
    async def get_simulation(key: str):
        return require(runtime().store.get("simulation", key))

    @app.get(PREFIX + "/devices")
    async def devices():
        return (runtime().store.get("device", "devices") or {}).get("devices", [])

    @app.post(PREFIX + "/devices")
    async def generate_devices(request: DeviceRequest):
        results = simulation.simulate_devices(request)
        runtime().store.write(
            "device",
            {"devices": results, "configuration": request.model_dump()},
            source="simulated",
            key="devices",
        )
        return results

    @app.post(PREFIX + "/assistant/chat")
    async def chat(request: ChatRequest):
        rt = runtime()
        row = rt.latest or {}
        question = request.question.lower()
        wanted = next(
            (
                field
                for words, field in (
                    (("dns",), "dns_ms"),
                    (("loss", "packet"), "loss_percent"),
                    (("signal", "channel"), "signal_dbm"),
                    (("disconnect", "stability"), "stability_percent"),
                    (("jitter",), "jitter_ms"),
                    (("slow", "latency"), "latency_ms"),
                )
                if any(word in question for word in words)
            ),
            None,
        )
        findings = row.get("diagnostics", [])
        related = (
            [item for item in findings if wanted in item["evidence"]]
            if wanted
            else findings
        )
        refs = []
        if row:
            refs.append(
                {"kind": "measurement", "id": row["id"], "timestamp": row["timestamp"]}
            )
        if "channel" in question:
            observed = await channels()
            suggestion = observed["recommendation"]
            if suggestion:
                candidates = ", ".join(str(value) for value in suggestion["candidates"])
                answer = (
                    f"Channels {candidates} have the lowest estimated overlap in the visible 2.4 GHz results. "
                    + suggestion["basis"]
                )
                refs.append(
                    {
                        "kind": "wifi_channels",
                        "visible_bss": sum(
                            item["visible"] for item in observed["channels"]
                        ),
                    }
                )
            else:
                answer = "There are no usable 2.4 GHz channel observations in the OS results. Open Wi-Fi Analyzer to inspect the available bands."
        elif any(word in question for word in ("test", "fail")):
            last = next(
                (run for run in rt.store.list("test") if run["status"] != "RUNNING"),
                None,
            )
            failed = (
                [
                    item
                    for item in last["results"]
                    if item["status"] in ("FAIL", "ERROR", "WARNING")
                ]
                if last
                else []
            )
            if last:
                refs.append(
                    {"kind": "test", "id": last["id"], "timestamp": last["started_at"]}
                )
            answer = " ".join(
                f"{item['name']}: {item['explanation']} {item['recommendation']}"
                for item in failed
            ) or (
                f"The latest completed suite reported {last['status']}."
                if last
                else "Run a diagnostic suite to collect test evidence."
            )
        elif related:
            item = related[0]
            answer = f"{item['title']}. {item['hypothesis']} {item['alternatives'][0]} {item['action']}"
        elif wanted and row.get(wanted) is not None:
            answer = f"The latest {wanted.replace('_', ' ')} reading is {row[wanted]}. Compare it with history and repeat the relevant check."
        elif wanted:
            answer = row.get("unavailable_reasons", {}).get(
                wanted, "This measurement is unavailable."
            )
        else:
            answer = "No matching incident is present in the latest sample. Run a diagnostic suite for protocol evidence."
        if request.provider == "ollama":
            try:
                async with httpx.AsyncClient(timeout=10, trust_env=False) as client:
                    response = await client.post(
                        "http://127.0.0.1:11434/api/generate",
                        json={
                            "model": "llama3.2",
                            "stream": False,
                            "prompt": f"Explain this diagnosis cautiously. Use only this evidence: {answer}",
                        },
                    )
                    response.raise_for_status()
                    answer = response.json()["response"]
            except (httpx.HTTPError, ValueError, KeyError) as error:
                raise HTTPException(
                    503, "Local Ollama with llama3.2 is unavailable"
                ) from error
        if request.provider == "gemini":
            key = os.getenv("NETSENSE_GEMINI_API_KEY")
            if not request.external_consent:
                raise HTTPException(
                    403, "Explicit consent is required to contact Gemini"
                )
            if not key:
                raise HTTPException(503, "Gemini is not configured")
            # Send only an allowlisted metric and its numeric value. Omit the question,
            # addresses, names, report references and raw test evidence.
            value = row.get(wanted) if wanted else None
            prompt = (
                (
                    f"Explain what the network metric {wanted} = {value} means in practical terms. "
                    "Use only that value and suggest a safe verification step."
                )
                if isinstance(value, (float, int))
                else (
                    "Explain how to interpret an unavailable network measurement without guessing a cause."
                )
            )
            try:
                async with httpx.AsyncClient(timeout=10, trust_env=False) as client:
                    response = await client.post(
                        "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent",
                        headers={"x-goog-api-key": key},
                        json={"contents": [{"parts": [{"text": prompt}]}]},
                    )
                    response.raise_for_status()
                    answer = response.json()["candidates"][0]["content"]["parts"][0][
                        "text"
                    ]
                    if not isinstance(answer, str):
                        raise ValueError("Invalid provider response")
            except (
                httpx.HTTPError,
                ValueError,
                KeyError,
                IndexError,
                TypeError,
            ) as error:
                raise HTTPException(
                    503, "Gemini could not return a response"
                ) from error
        return {"answer": answer, "references": refs, "provider": request.provider}

    @app.get(PREFIX + "/reports")
    async def reports():
        return {
            "tests": runtime().store.list("test"),
            "incidents": runtime().store.list("diagnostic"),
            "samples": len(runtime().store.list("metric", limit=1500)),
        }

    @app.get(PREFIX + "/reports/{key}/{format}")
    async def export(key: str, format: str):
        row = require(runtime().store.get("test", key))
        fields = [
            "check",
            "name",
            "executed_at",
            "target",
            "result",
            "expected",
            "status",
            "duration_ms",
            "explanation",
            "recommendation",
        ]
        if format == "json":
            return JSONResponse(
                row,
                headers={
                    "Content-Disposition": "attachment; filename=netsense-report.json"
                },
            )
        if format == "csv":
            out = io.StringIO()
            writer = csv.writer(out)

            def cell(value):
                safe = json.dumps(value) if isinstance(value, dict) else value
                return (
                    "'" + safe
                    if isinstance(safe, str)
                    and safe.lstrip().startswith(("=", "+", "-", "@"))
                    else safe
                )

            writer.writerow(fields)
            writer.writerows(
                [
                    [cell(result.get(field)) for field in fields]
                    for result in row["results"]
                ]
            )
            return Response(
                out.getvalue(),
                media_type="text/csv",
                headers={
                    "Content-Disposition": "attachment; filename=netsense-report.csv"
                },
            )
        if format == "html":
            escape = lambda value: html.escape(str(value))  # noqa: E731
            body = "".join(
                "<tr>"
                + "".join(
                    f"<td>{escape(result.get(field))}</td>" for field in fields[1:]
                )
                + "</tr>"
                for result in row["results"]
            )
            header = "".join(
                f"<th>{escape(field.replace('_', ' ').title())}</th>"
                for field in fields[1:]
            )
            doc = (
                f'<!doctype html><html lang="en"><meta charset="utf-8"><title>NetSense AI report</title>'
                "<style>body{font:15px system-ui;margin:2rem;color:#142736}table{border-collapse:collapse}th,td"
                "{padding:.7rem;border:1px solid #bbc8cf;text-align:left;vertical-align:top}</style>"
                f"<h1>NetSense AI diagnostic report</h1><p>{escape(row['status'])} · {escape(row['started_at'])}</p>"
                f"<table><thead><tr>{header}</tr></thead><tbody>{body}</tbody></table></html>"
            )
            return Response(
                doc,
                media_type="text/html",
                headers={
                    "Content-Disposition": "attachment; filename=netsense-report.html"
                },
            )
        raise HTTPException(404, "Export format not found")

    @app.get(PREFIX + "/settings")
    async def settings():
        return runtime().settings

    @app.patch(PREFIX + "/settings")
    async def update_settings(request: SettingsPatch):
        rt = runtime()
        values = request.model_dump(exclude_unset=True)
        if any(value is None for key, value in values.items() if key != "interface"):
            raise HTTPException(422, "Only the interface selection may be null")
        if values.get("interface") and values["interface"] not in [
            item["name"] for item in network.interfaces()
        ]:
            raise HTTPException(422, "Interface was not found")
        proposed = Settings(**{**rt.settings.model_dump(), **values})
        rt.store.write("settings", proposed.model_dump(), key="settings")
        if proposed.scheduled_minutes != rt.settings.scheduled_minutes:
            rt.next_schedule = time.monotonic() + proposed.scheduled_minutes * 60
        rt.settings = proposed
        return proposed

    @app.exception_handler(500)
    async def internal_error(_request: Request, error: Exception):
        logging.getLogger(__name__).error(
            "Unhandled application error (%s)", type(error).__name__
        )
        return JSONResponse({"detail": "Unexpected application error"}, status_code=500)

    app.include_router(workflow_router)

    if (FRONTEND / "index.html").is_file():
        app.mount("/assets", StaticFiles(directory=FRONTEND / "assets"), name="assets")

        @app.get("/", include_in_schema=False)
        async def dashboard():
            return FileResponse(FRONTEND / "index.html")

    return app


app = create_app()
