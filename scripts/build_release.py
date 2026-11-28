"""Build the cross-platform NetSense preview ZIP and its SHA-256 checksum."""

import argparse
import hashlib
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
RELEASE_FILES = (
    "LICENSE",
    "SECURITY.md",
    "docs/QUICKSTART.md",
    "start-linux.sh",
    "start-windows.cmd",
    "scripts/launch_release.py",
    "scripts/backup.py",
    "scripts/soak_report.py",
    "backend/requirements-runtime.txt",
    "backend/requirements-linux-py312.lock",
    "frontend/dist/index.html",
)


def frontend_notices() -> str:
    frontend = ROOT / "frontend"
    lock = json.loads((frontend / "package-lock.json").read_text(encoding="utf-8"))
    packages = {
        name: item
        for name, item in lock["packages"].items()
        if name and (not item.get("dev") or name == "node_modules/tailwindcss")
    }
    notices = ["NetSense AI dashboard third-party notices"]
    for path, spec in sorted(packages.items()):
        package = frontend / path
        if spec.get("optional") and not package.is_dir():
            continue
        metadata = json.loads((package / "package.json").read_text(encoding="utf-8"))
        if metadata["version"] != spec["version"]:
            raise ValueError(f"Run npm ci before packaging {path}")
        notices.append(
            f"--- {metadata['name']} {spec['version']} ({metadata.get('license', 'see notices')}) ---"
        )
        files = [
            item
            for item in sorted(package.iterdir())
            if item.is_file()
            and item.name.lower().startswith(
                ("license", "licence", "notice", "copying")
            )
        ]
        if not files:
            raise ValueError(f"No license notice found for {path}")
        notices.extend(file.read_text(encoding="utf-8").strip() for file in files)
    return "\n\n".join(notices) + "\n"


def build(version: str, output: Path) -> tuple[Path, Path]:
    frontend_version = json.loads(
        (ROOT / "frontend/package.json").read_text(encoding="utf-8")
    )["version"]
    if version != frontend_version:
        raise ValueError(
            f"Release version must match frontend/package.json ({frontend_version})"
        )
    assets = sorted(
        asset
        for asset in (ROOT / "frontend/dist/assets").iterdir()
        if asset.is_file() and asset.suffix in {".css", ".js"}
    )
    if not assets:
        raise ValueError("Build the frontend before packaging")
    files = sorted(
        {ROOT / path for path in RELEASE_FILES}
        | set((ROOT / "backend/app").glob("*.py"))
        | set(assets)
    )
    for path in files:
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"Invalid release file {path.relative_to(ROOT)}")

    notices = frontend_notices()
    prefix = f"NetSense-AI-v{version}"
    output.mkdir(parents=True, exist_ok=True)
    archive = output / f"{prefix}.zip"
    checksum = output / f"{archive.name}.sha256"
    with ZipFile(archive, "w", compression=ZIP_DEFLATED) as package:
        for path in files:
            relative = path.relative_to(ROOT).as_posix()
            entry = ZipInfo(f"{prefix}/{relative}")
            entry.create_system = 3
            mode = 0o755 if relative == "start-linux.sh" else 0o644
            entry.external_attr = (0o100000 | mode) << 16
            content = path.read_bytes()
            if relative == "start-windows.cmd":
                content = content.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
            package.writestr(entry, content, compress_type=ZIP_DEFLATED)
        package.writestr(f"{prefix}/THIRD_PARTY_NOTICES.txt", notices)
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    checksum.write_text(f"{digest}  {archive.name}\n", encoding="ascii", newline="\n")
    return archive, checksum


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    for file in build(args.version, args.output):
        print(file)
