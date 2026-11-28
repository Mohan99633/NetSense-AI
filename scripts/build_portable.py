"""Add a relocatable Python runtime and dependencies to a NetSense release ZIP."""

import argparse
import hashlib
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

WINDOWS = sys.platform == "win32"
PLATFORM = "windows" if WINDOWS else "linux"
PYTHON_VERSION = "3.12.13"


def build(base: Path, output: Path) -> Path:
    with TemporaryDirectory(prefix="netsense-portable-") as directory:
        staging = Path(directory)
        with ZipFile(base) as package:
            package.extractall(staging)
        project = staging / base.stem
        runtime = project / "runtime"
        source_python = Path(
            subprocess.check_output(
                ["uv", "python", "find", "--managed-python", PYTHON_VERSION], text=True
            ).strip()
        ).resolve()
        source_runtime = (
            source_python.parent if WINDOWS else source_python.parent.parent
        )
        shutil.copytree(
            source_runtime,
            runtime,
            ignore=shutil.ignore_patterns(
                "__pycache__", "*.pyc", "site-packages", "Scripts", "include", "idle*"
            ),
        )
        bundled_python = runtime / ("python.exe" if WINDOWS else "bin/python3.12")
        if not bundled_python.is_file():
            raise ValueError("The portable Python runtime is missing")
        dependencies = project / "dependencies"
        options = (
            []
            if WINDOWS
            else [
                "--constraint",
                str(project / "backend/requirements-linux-py312.lock"),
            ]
        )
        subprocess.run(
            [
                "uv",
                "pip",
                "install",
                "--python",
                str(bundled_python),
                "--target",
                str(dependencies),
                "--only-binary",
                ":all:",
                "--no-compile-bytecode",
                "-r",
                str(project / "backend/requirements-runtime.txt"),
                *options,
            ],
            check=True,
        )
        if not any(
            "license" in item.name.lower()
            for item in runtime.rglob("*")
            if item.is_file()
        ):
            raise ValueError("The portable Python runtime is missing license notices")
        if not list(dependencies.glob("*.dist-info/*")):
            raise ValueError("The dependency install is incomplete")

        output.mkdir(parents=True, exist_ok=True)
        archive = output / f"{base.stem}-{PLATFORM}-x64.zip"
        with ZipFile(
            archive, "w", compression=ZIP_DEFLATED, compresslevel=5
        ) as package:
            for item in sorted(project.rglob("*")):
                if item.is_file():
                    package.write(item, item.relative_to(staging))
        with archive.open("rb") as contents:
            digest = hashlib.file_digest(contents, "sha256").hexdigest()
        archive.with_name(archive.name + ".sha256").write_text(
            f"{digest}  {archive.name}\n", encoding="ascii", newline="\n"
        )
        return archive


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    print(build(args.base, args.output))
