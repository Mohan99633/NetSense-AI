"""Test the exact preview ZIP on a clean Windows or Linux release runner."""

import argparse
import hashlib
import json
import os
import re
import signal
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.error import URLError
from urllib.request import ProxyHandler, Request, build_opener
from zipfile import ZipFile

URL = "http://127.0.0.1:8000"
HTTP = build_opener(ProxyHandler({}))
WINDOWS = sys.platform == "win32"


def fetch(path: str) -> bytes:
    with HTTP.open(URL + path, timeout=2) as response:
        return response.read()


def verify_archive(archive: Path) -> None:
    checksum = archive.with_name(archive.name + ".sha256").read_text(encoding="ascii")
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    if checksum.split() != [digest, archive.name]:
        raise ValueError("Release checksum does not match the archive")
    with ZipFile(archive) as package:
        if package.testzip() is not None:
            raise ValueError("Release ZIP file integrity check failed")
        for name in package.namelist():
            if {".env", ".venv", "data", "node_modules", "tests"} & set(
                name.split("/")[1:2]
            ):
                raise ValueError(f"Unexpected file in release archive: {name}")


def wait_for_startup(process: subprocess.Popen) -> None:
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError("The packaged launcher exited during startup")
        try:
            if json.loads(fetch("/api/v1/health"))["monitor"] == "Collecting":
                return
        except (URLError, TimeoutError):
            pass
        time.sleep(0.5)
    raise RuntimeError("The packaged launcher did not start collecting measurements")


def stop(process: subprocess.Popen) -> None:
    if WINDOWS:
        if process.poll() is None:
            subprocess.run(
                ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=True,
            )
    else:
        try:
            os.killpg(process.pid, signal.SIGINT)
        except ProcessLookupError:
            pass
    process.wait(timeout=15)
    for _ in range(50):
        try:
            socket.create_connection(("127.0.0.1", 8000), timeout=0.2).close()
        except OSError:
            return
        time.sleep(0.1)
    raise RuntimeError("The packaged server did not release port 8000")


@contextmanager
def launch(root: Path, env: dict[str, str], log: Path):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(1)
        if probe.connect_ex(("127.0.0.1", 8000)) == 0:
            raise RuntimeError(
                "Release smoke test requires an unused loopback port 8000"
            )
    command = (
        ["cmd.exe", "/d", "/c", "start-windows.cmd", "--no-browser"]
        if WINDOWS
        else ["bash", "start-linux.sh", "--no-browser"]
    )
    try:
        with log.open("wb") as output:
            process = subprocess.Popen(
                command,
                cwd=root,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=subprocess.STDOUT,
                start_new_session=not WINDOWS,
            )
            try:
                wait_for_startup(process)
                yield
            finally:
                stop(process)
    except Exception:
        print(log.read_text(encoding="utf-8", errors="replace"))
        raise


def check_dashboard(version: str) -> None:
    home = fetch("/")
    if b"NetSense AI" not in home:
        raise ValueError("Packaged dashboard did not load")
    assets = re.findall(rb'(?:src|href)="(/assets/[^"]+)"', home)
    if not assets or not any(asset.endswith(b".js") for asset in assets):
        raise ValueError("Packaged dashboard did not reference built assets")
    for asset in assets:
        if not fetch(asset.decode()):
            raise ValueError("Packaged dashboard asset could not be loaded")
    if json.loads(fetch("/openapi.json"))["info"]["version"] != version:
        raise ValueError("Backend version does not match the release ZIP")


def smoke(archive: Path) -> None:
    verify_archive(archive)
    bundle = re.fullmatch(
        r"(NetSense-AI-v(\d+\.\d+\.\d+))-(windows|linux)-x64", archive.stem
    )
    project = bundle[1] if bundle else archive.stem
    version = project.removeprefix("NetSense-AI-v")
    with tempfile.TemporaryDirectory(prefix="netsense-release-") as directory:
        root = Path(directory)
        home = root / "user data"
        env = dict(os.environ, NETSENSE_TEST_URL="", NETSENSE_DNS_SERVER="")
        env.pop("NETSENSE_DATA", None)
        env["LOCALAPPDATA" if WINDOWS else "XDG_DATA_HOME"] = str(home)
        data_dir = home / ("NetSenseAI" if WINDOWS else "netsense-ai")
        with ZipFile(archive) as package:
            for folder in (root / "first install", root / "replacement install"):
                package.extractall(folder)
                if not WINDOWS:
                    for entry in package.infolist():
                        if entry.external_attr >> 16 & 0o100:
                            (folder / entry.filename).chmod(0o755)
        first = root / "first install" / project
        replacement = root / "replacement install" / project
        if bundle:
            expected = "windows" if WINDOWS else "linux"
            if bundle[3] != expected:
                raise ValueError("The portable ZIP targets the wrong platform")
            env["PIP_NO_INDEX"] = "1"
            env["UV_OFFLINE"] = "1"
            env["PATH"] = (
                str(Path(os.environ["SystemRoot"]) / "System32")
                if WINDOWS
                else "/usr/bin:/bin"
            )
        notices = (first / "THIRD_PARTY_NOTICES.txt").read_text(encoding="utf-8")
        if "react " not in notices or "tailwindcss " not in notices:
            raise ValueError("Bundled dashboard notices are incomplete")
        log = root / "launch.log"
        with launch(first, env, log):
            check_dashboard(version)
            request = Request(
                URL + "/api/v1/settings",
                data=b'{"interval_seconds":7}',
                method="PATCH",
                headers={"Content-Type": "application/json"},
            )
            with HTTP.open(request, timeout=2) as response:
                if json.load(response)["interval_seconds"] != 7:
                    raise ValueError("Could not save settings in the packaged app")
            if not (data_dir / "netsense.sqlite3").is_file():
                raise ValueError("The packaged app did not use the user data directory")
        if "Uvicorn running on " + URL not in log.read_text(
            encoding="utf-8", errors="replace"
        ):
            raise ValueError(
                "The packaged app did not bind to the expected loopback address"
            )
        if bundle:
            if (first / ".venv").exists():
                raise ValueError(
                    "The portable launcher attempted to create an environment"
                )
            with launch(first, env, log):
                check_dashboard(version)
        else:
            stamp = first / ".venv/.netsense-runtime"
            previous = stamp.stat().st_mtime_ns
            with launch(first, {**env, "PIP_NO_INDEX": "1"}, log):
                if stamp.stat().st_mtime_ns != previous:
                    raise ValueError(
                        "The second launch did not reuse its installed environment"
                    )
        with launch(replacement, env, log):
            if json.loads(fetch("/api/v1/settings"))["interval_seconds"] != 7:
                raise ValueError("Replacing the release folder lost user settings")
    print(
        "Release ZIP passed fresh install, dashboard, restart, and data persistence checks."
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    try:
        smoke(parser.parse_args().archive.resolve())
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        message = (
            str(error).replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
        )
        print(f"::error::{message}")
        raise SystemExit(1) from error
