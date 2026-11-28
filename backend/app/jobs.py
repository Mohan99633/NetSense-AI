"""Bounded local operations. Callers may wait or poll the same job."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from uuid import uuid4

from fastapi import HTTPException
from fastapi.responses import JSONResponse


class Jobs:
    def __init__(self) -> None:
        self.records: dict[str, dict] = {}
        self.tasks: dict[str, asyncio.Task] = {}

    def busy(self, group: str) -> bool:
        return any(self.records[key]["group"] == group for key in self.tasks)

    async def submit(
        self, group: str, operation: Callable[[], Awaitable[dict]], background: bool
    ):
        if self.busy(group):
            raise HTTPException(409, f"A {group} operation is already running")
        if len(self.records) >= 16:
            oldest = next(key for key in self.records if key not in self.tasks)
            del self.records[oldest]
        key = uuid4().hex
        record: dict = {"id": key, "group": group, "status": "RUNNING"}
        self.records[key] = record

        async def perform():
            try:
                record["result"] = await operation()
                record["status"] = "PASS"
            except (ValueError, HTTPException) as error:
                record.update(
                    status="ERROR",
                    detail=str(error)
                    if isinstance(error, ValueError)
                    else error.detail,
                    http_status=409
                    if isinstance(error, ValueError)
                    else error.status_code,
                )
            except asyncio.CancelledError:
                record["status"] = "CANCELLED"
            except Exception:
                logging.getLogger(__name__).exception(
                    "Local %s operation failed", group
                )
                record.update(
                    status="ERROR", detail="Local operation failed", http_status=500
                )

        task = asyncio.create_task(perform())
        self.tasks[key] = task

        def finished(done):
            self.tasks.pop(key, None)
            if done.cancelled():
                record["status"] = "CANCELLED"

        task.add_done_callback(finished)
        if background:
            return JSONResponse(
                dict(record),
                status_code=202,
                headers={"Location": f"/api/v1/jobs/{key}"},
            )
        await asyncio.shield(task)
        if record["status"] != "PASS":
            raise HTTPException(
                record.get("http_status", 409),
                record.get("detail", "Operation cancelled"),
            )
        return record["result"]

    def get(self, key: str) -> dict:
        if key not in self.records:
            raise HTTPException(404, "Job expired or unknown")
        return self.records[key]

    async def cancel(self, key: str) -> dict:
        record = self.get(key)
        task = self.tasks.get(key)
        if task and not task.done():
            if not task.cancelling():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        return record

    async def close(self) -> None:
        await asyncio.gather(*(self.cancel(key) for key in list(self.tasks)))
