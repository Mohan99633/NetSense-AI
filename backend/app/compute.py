"""Run CPU work in a disposable local worker so cancellation releases its resources."""

import asyncio
import json
import pickle
import sys
from collections.abc import Callable
from typing import Any


async def calculate(operation: str, *args):
    # The API accepts structured values only. No client or stored pickle is loaded.
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "backend.app.compute",
        operation,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
    )
    try:
        stdout, _ = await process.communicate(
            json.dumps(args, allow_nan=False).encode()
        )
    finally:
        if process.returncode is None:
            try:
                process.kill()
            except ProcessLookupError:
                pass
            await process.wait()
    if process.returncode:
        raise RuntimeError("Local calculation exited unexpectedly")
    status, result = pickle.loads(stdout)
    if status == "error":
        raise ValueError(result)
    return result


def main() -> None:
    from . import analysis, field, simulation
    from .schemas import SimulationRequest

    operations: dict[str, Callable[..., Any]] = {
        "train": analysis.fit_live,
        "evaluate": analysis.evaluate,
        "field": field.evaluate_sessions,
        "simulate": lambda config: simulation.comparison(SimulationRequest(**config)),
    }
    args = json.load(sys.stdin.buffer)
    try:
        result = ("ok", operations[sys.argv[1]](*args))
    except ValueError as error:
        result = ("error", str(error))
    pickle.dump(result, sys.stdout.buffer)


if __name__ == "__main__":
    main()
