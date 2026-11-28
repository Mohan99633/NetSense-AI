"""Local workflow routes for investigations, replay and field validation."""

import math
import time
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import AwareDatetime, Field

from . import field, network, triage
from .compute import calculate
from .runtime import Runtime
from .schemas import Input, RunRequest

router = APIRouter(prefix="/api/v1")
MAX_WINDOW = timedelta(hours=1)
MAX_SAMPLES = 2000


class Intervention(Input):
    action: Literal["reconnect", "signal", "repeat"]


class Window(Input):
    start: AwareDatetime
    end: AwareDatetime


class Session(Window):
    label: Literal["healthy", "issue"]
    scenario: Literal[
        "wifi", "ethernet", "sleep_resume", "adapter_change", "roaming", "other"
    ]


class FieldEvaluation(Input):
    sessions: list[str] = Field(min_length=3, max_length=12)


def launch_suite(rt: Runtime, request: RunRequest) -> dict:
    if rt.tasks:
        raise HTTPException(409, "A diagnostic suite is already running")
    if time.monotonic() - rt.last_test < 5:
        raise HTTPException(429, "Wait five seconds between diagnostic runs")
    return rt.launch(request)


def load_investigation(rt: Runtime, key: str) -> dict:
    saved = rt.store.get("investigation", key)
    if saved is None:
        raise HTTPException(404, "Investigation not found")
    return saved


def investigation_view(rt: Runtime, saved: dict) -> dict:
    before = rt.store.get("test", saved["before"])
    after = rt.store.get("test", saved["after"]) if saved.get("after") else None
    recommended = triage.recommendation(before)
    return {
        "id": saved["id"],
        "timestamp": saved["timestamp"],
        "action": saved.get("action"),
        "wait_seconds": math.ceil(max(0, 5 - (time.monotonic() - rt.last_test))),
        "suggested_action": recommended,
        "options": triage.CHANGES,
        "baseline_status": before["status"] if before else "EXPIRED",
        "baseline": triage.evidence(before),
        "followup_status": after["status"] if after else None,
        "comparison": triage.compare(before, after),
    }


@router.get("/investigations")
async def investigations(request: Request):
    rt: Runtime = request.app.state.runtime
    return [
        investigation_view(rt, row) for row in rt.store.list("investigation", limit=20)
    ]


@router.post("/investigations", status_code=201)
async def start_investigation(request: Request):
    rt: Runtime = request.app.state.runtime
    if not rt.latest or rt.latest.get("historical") or rt.status != "Collecting":
        raise HTTPException(
            409, "Wait until the monitor has collected a fresh local sample"
        )
    suite = launch_suite(rt, RunRequest(checks=list(triage.CHECKS), retries=0))
    saved = rt.store.write(
        "investigation", {"before": suite["id"], "after": None, "action": None}
    )
    return investigation_view(rt, saved)


@router.get("/investigations/{key}")
async def investigation(request: Request, key: str):
    rt: Runtime = request.app.state.runtime
    return investigation_view(rt, load_investigation(rt, key))


@router.post("/investigations/{key}/verify", status_code=202)
async def verify(request: Request, key: str, intervention: Intervention):
    rt: Runtime = request.app.state.runtime
    saved = load_investigation(rt, key)
    before = rt.store.get("test", saved["before"])
    if before is None or before["status"] in ("RUNNING", "CANCELLED", "ERROR"):
        raise HTTPException(409, "A completed baseline is required")
    if saved["after"]:
        return investigation_view(rt, saved)
    if not rt.latest or rt.latest.get("historical") or rt.status != "Collecting":
        raise HTTPException(
            409, "Wait for a fresh observation before repeating the checks"
        )
    suite = launch_suite(rt, RunRequest(checks=list(triage.CHECKS), retries=0))
    saved = rt.store.write(
        "investigation",
        {**saved, "after": suite["id"], "action": intervention.action},
        key=key,
    )
    return investigation_view(rt, saved)


def bounds(start: datetime, end: datetime) -> tuple[str, str]:
    if not timedelta(0) < end - start <= MAX_WINDOW or end > datetime.now(
        UTC
    ) + timedelta(seconds=15):
        raise HTTPException(
            422,
            "Use a chronological window of up to one hour ending by the current time",
        )
    return triage.utc(start), triage.utc(end)


def samples(rt: Runtime, start: str, end: str) -> list[dict]:
    rows = rt.store.list("metric", since=start, until=end, limit=MAX_SAMPLES + 1)
    if len(rows) > MAX_SAMPLES:
        raise HTTPException(
            422, "Select a shorter window containing at most 2,000 samples"
        )
    return list(reversed(rows))


@router.get("/replay")
async def get_replay(
    request: Request, start: AwareDatetime, end: AwareDatetime, download: bool = False
):
    rt: Runtime = request.app.state.runtime
    left, right = bounds(start, end)
    rows = samples(rt, left, right)
    previous = rt.store.list("metric", until=left, limit=1)
    if previous and previous[0]["timestamp"] < left:
        rows.insert(0, previous[0])
    recent_runs = rt.store.list("test", since=left, limit=1000)
    result = triage.replay(rows, recent_runs, left, right)
    if download:
        return JSONResponse(
            result,
            headers={
                "Content-Disposition": 'attachment; filename="netsense-replay.json"'
            },
        )
    return result


@router.get("/system/readiness")
async def get_readiness(request: Request):
    rt: Runtime = request.app.state.runtime
    return field.readiness(
        rt.latest or {}, network.capabilities(), bool(rt.checks.url), rt.status
    )


@router.get("/field-sessions")
async def field_sessions(request: Request):
    rt: Runtime = request.app.state.runtime
    return rt.store.list("field_session", limit=100)


@router.post("/field-sessions", status_code=201)
async def label_session(request: Request, session: Session):
    rt: Runtime = request.app.state.runtime
    start, end = bounds(session.start, session.end)
    rows = samples(rt, start, end)
    if len(rows) < 3:
        raise HTTPException(
            409, "This window needs at least three recorded observations"
        )
    # Use actual observed bounds, and keep captures disjoint so a sample can
    # never be both training evidence and holdout evidence.
    start, end = rows[0]["timestamp"], rows[-1]["timestamp"]
    existing = rt.store.list("field_session", limit=1000)
    if len(existing) >= 1000:
        raise HTTPException(
            409, "Remove an older labeled session before adding a new one"
        )
    if any(row["start"] <= end and start <= row["end"] for row in existing):
        raise HTTPException(
            409, "These observations overlap an already labeled session"
        )
    interfaces = {row.get("interface") for row in rows}
    interface = next(iter(interfaces)) if len(interfaces) == 1 else None
    return rt.store.write(
        "field_session",
        {
            "start": start,
            "end": end,
            "interface": interface,
            "label": session.label,
            "scenario": session.scenario,
            "sample_count": len(rows),
        },
    )


@router.delete("/field-sessions/{key}", status_code=204)
async def delete_session(request: Request, key: str):
    rt: Runtime = request.app.state.runtime
    rt.store.remove("field_session", key)


@router.post("/field-sessions/evaluate")
async def evaluate_field(
    request: Request, selection: FieldEvaluation, background: bool = False
):
    rt: Runtime = request.app.state.runtime
    sessions = []
    observations = {}
    for key in dict.fromkeys(selection.sessions):
        row = rt.store.get("field_session", key)
        if row is None:
            raise HTTPException(404, "A labeled session was not found")
        sessions.append(row)
        records = samples(rt, row["start"], row["end"])
        if len(records) != row["sample_count"]:
            raise HTTPException(
                409, "Some original observations have expired. Select a newer session."
            )
        observations[key] = records
    interfaces = {row["interface"] for row in sessions}
    if len(interfaces) != 1 or None in interfaces:
        raise HTTPException(
            409, "Select sessions recorded on the same single interface"
        )

    async def operation():
        return await calculate("field", sessions, observations)

    return await rt.jobs.submit("model", operation, background)
