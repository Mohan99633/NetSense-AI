"""Create a consistent SQLite backup, including committed WAL writes."""

import argparse
import sqlite3
from contextlib import closing
from pathlib import Path


def backup(source: Path, destination: Path) -> None:
    if not source.is_file() or destination.exists():
        raise ValueError("Provide an existing source and a new destination")
    destination.touch(mode=0o600, exist_ok=False)
    with closing(
        sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)
    ) as database:
        with closing(sqlite3.connect(destination)) as copy:
            database.backup(copy)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    arguments = parser.parse_args()
    backup(arguments.source, arguments.destination)
