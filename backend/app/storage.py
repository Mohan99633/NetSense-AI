"""Small versioned SQLite event store. Each write is its own transaction."""

import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

from sqlalchemy import (
    JSON,
    Column,
    Index,
    MetaData,
    String,
    Table,
    create_engine,
    delete,
    event,
    select,
)
from sqlalchemy.engine import URL

ROOT = Path(__file__).resolve().parents[2]
DATA = Path(os.getenv("NETSENSE_DATA", str(ROOT / "data")))
metadata = MetaData()
records = Table(
    "records",
    metadata,
    Column("id", String, primary_key=True),
    Column("kind", String, nullable=False),
    Column("source", String, nullable=False),
    Column("timestamp", String, nullable=False),
    Column("payload", JSON, nullable=False),
)
Index(
    "ix_records_kind_source_time", records.c.kind, records.c.source, records.c.timestamp
)


def now() -> str:
    return datetime.now(UTC).isoformat()


class Store:
    def __init__(self, directory: Path):
        directory.mkdir(parents=True, exist_ok=True)
        self.path = directory / "netsense.sqlite3"
        self.engine = create_engine(URL.create("sqlite", database=str(self.path)))

        @event.listens_for(self.engine, "connect")
        def sqlite_pragmas(connection: Any, _: Any) -> None:
            connection.execute("PRAGMA busy_timeout=5000")

        with self.engine.connect() as connection:
            connection.exec_driver_sql("PRAGMA journal_mode=WAL")
        with self.engine.begin() as connection:
            version = connection.exec_driver_sql("PRAGMA user_version").scalar_one()
            if version == 0:
                metadata.create_all(connection)
                connection.exec_driver_sql("PRAGMA user_version=1")
            elif version != 1:
                raise RuntimeError(f"Unsupported database schema version {version}")

    def write(
        self, kind: str, payload: dict, *, source: str = "live", key: str | None = None
    ) -> dict:
        row = {
            **payload,
            "id": key or uuid4().hex,
            "source": source,
            "timestamp": now(),
        }
        with self.engine.begin() as connection:
            if key is not None:
                connection.execute(delete(records).where(records.c.id == key))
            connection.execute(
                records.insert().values(
                    id=row["id"],
                    kind=kind,
                    source=source,
                    timestamp=row["timestamp"],
                    payload=row,
                )
            )
        return row

    def list(
        self,
        kind: str,
        *,
        source: str = "live",
        limit: int = 100,
        since: str | None = None,
        until: str | None = None,
    ) -> list[dict]:
        query = select(records.c.payload).where(
            records.c.kind == kind, records.c.source == source
        )
        if since is not None:
            query = query.where(records.c.timestamp >= since)
        if until is not None:
            query = query.where(records.c.timestamp <= until)
        with self.engine.connect() as connection:
            return list(
                connection.scalars(
                    query.order_by(
                        records.c.timestamp.desc(), records.c.id.desc()
                    ).limit(limit)
                )
            )

    def get(self, kind: str, key: str) -> dict | None:
        with self.engine.connect() as connection:
            return connection.scalar(
                select(records.c.payload).where(
                    records.c.kind == kind, records.c.id == key
                )
            )

    def remove(self, kind: str, key: str) -> None:
        with self.engine.begin() as connection:
            connection.execute(
                delete(records).where(records.c.kind == kind, records.c.id == key)
            )

    def prune(self, days: int) -> None:
        cutoff = (datetime.now(UTC) - timedelta(days=days)).isoformat()
        with self.engine.begin() as connection:
            connection.execute(
                delete(records).where(
                    records.c.timestamp < cutoff,
                    records.c.kind.in_(
                        [
                            "metric",
                            "test",
                            "event",
                            "diagnostic",
                            "investigation",
                            "field_session",
                            "simulation",
                            "ns3",
                            "wifi_scan",
                        ]
                    ),
                )
            )

    def close(self) -> None:
        self.engine.dispose()
