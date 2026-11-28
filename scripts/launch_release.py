"""Start the prebuilt NetSense AI download."""

import argparse
import hashlib
import json
import os
import platform
import socket
import subprocess
import sys
import time
import venv
import webbrowser
from pathlib import Path
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener

ROOT = Path(__file__).resolve().parents[1]
PORT = 8000
URL = f"http://127.0.0.1:{PORT}"
WINDOWS = sys.platform == "win32"


def data_directory() -> Path:
    override = os.environ.get("NETSENSE_DATA")
    if override:
        return Path(override).expanduser().resolve()
    if WINDOWS:
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local")
        return (base / "NetSenseAI").expanduser().resolve()
    base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    return (base / "netsense-ai").expanduser().resolve()


def runtime_python() -> Path:
    environment = ROOT / ".venv"
    executable = environment / ("Scripts/python.exe" if WINDOWS else "bin/python")
    requirements = ROOT / "backend/requirements-runtime.txt"
    install_options = ["-r", str(requirements)]
    fingerprint = hashlib.sha256(requirements.read_bytes())
    if not WINDOWS:
        constraints = ROOT / "backend/requirements-linux-py312.lock"
        install_options.extend(("-c", str(constraints)))
        fingerprint.update(constraints.read_bytes())
    fingerprint.update(sys.version.encode())
    stamp = environment / ".netsense-runtime"
    expected = fingerprint.hexdigest() + "\n"
    if executable.is_file() and stamp.is_file() and stamp.read_text() == expected:
        return executable

    stamp.unlink(missing_ok=True)
    print(
        "Installing NetSense AI runtime dependencies. Internet access is needed for setup.",
        flush=True,
    )
    venv.EnvBuilder(with_pip=True).create(environment)
    installed = subprocess.run(
        [
            str(executable),
            "-m",
            "pip",
            "install",
            "--disable-pip-version-check",
            *install_options,
        ],
        cwd=ROOT,
    )
    if installed.returncode:
        raise RuntimeError(
            "Dependency installation failed. Check the connection and run the launcher again."
        )
    stamp.write_text(expected)
    return executable


def ensure_port_available() -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        # A recently stopped service can leave TCP connections in TIME_WAIT on Linux.
        if not WINDOWS:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind(("127.0.0.1", PORT))
        except OSError as error:
            raise RuntimeError(
                f"Port {PORT} is occupied or unavailable. Stop the service using it and retry."
            ) from error


def wait_for_health(server: subprocess.Popen) -> None:
    opener = build_opener(ProxyHandler({}))
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        if server.poll() is not None:
            raise RuntimeError(
                "NetSense AI stopped before it became ready. Check the server output above."
            )
        try:
            with opener.open(URL + "/api/v1/health", timeout=1) as response:
                if json.load(response).get("status") == "ok":
                    return
        except (URLError, TimeoutError, ValueError):
            pass
        time.sleep(0.25)
    raise RuntimeError(
        f"NetSense AI did not respond at {URL}. Check the server output above."
    )


def run(open_browser: bool) -> int:
    if (
        sys.version_info[:2] != (3, 12)
        or platform.machine().lower() not in {"amd64", "x86_64"}
        or sys.maxsize <= 2**32
    ):
        raise RuntimeError("Install 64-bit Python 3.12 for an x86-64 computer.")
    if not (WINDOWS or sys.platform == "linux"):
        raise RuntimeError("This preview supports Windows and Linux.")
    if not (ROOT / "frontend/dist/index.html").is_file():
        raise RuntimeError(
            "The dashboard build is missing. Extract the NetSense AI release ZIP before starting it."
        )

    ensure_port_available()
    bundled = ROOT / "runtime" / ("python.exe" if WINDOWS else "bin/python3.12")
    executable = bundled if bundled.is_file() else runtime_python()
    env = dict(os.environ)
    if executable == bundled:
        env.pop("PYTHONHOME", None)
        env.update(PYTHONPATH=str(ROOT / "dependencies"), PYTHONNOUSERSITE="1")
    data = data_directory()
    data.mkdir(parents=True, exist_ok=True)
    server = subprocess.Popen(
        [
            str(executable),
            "-m",
            "uvicorn",
            "backend.app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(PORT),
        ],
        cwd=ROOT,
        env={**env, "NETSENSE_DATA": str(data)},
    )
    try:
        wait_for_health(server)
        print(f"NetSense AI is ready at {URL}. Press Ctrl+C to stop it.", flush=True)
        if open_browser:
            try:
                webbrowser.open(URL)
            except webbrowser.Error:
                pass
        return server.wait()
    except KeyboardInterrupt:
        return 0
    finally:
        if server.poll() is None:
            server.terminate()
            try:
                server.wait(timeout=8)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Print the local URL without opening it.",
    )
    args = parser.parse_args()
    try:
        return run(not args.no_browser)
    except (OSError, RuntimeError, subprocess.CalledProcessError) as error:
        print(f"NetSense AI could not start. {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
