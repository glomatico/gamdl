"""Stage pinned submodule sources without Git, downloads or external patch tools.

Run this before invoking maturin directly. PEP 517/660 builds call it through
backend.py, including when rebuilding an unpacked source distribution.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path


def write(path: Path, data: bytes) -> None:
    """Avoid changing mtimes on repeated metadata/build/editable hooks."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.is_file() or path.read_bytes() != data:
        path.write_bytes(data)


def stage(root: Path) -> None:
    pins = json.loads((root / "build_support/dependencies.json").read_text())
    vendor = root / "src/gamdl/_vendor"
    for name, pin in pins.items():
        upstream = root / pin["path"]
        package = upstream / pin["python"]
        if (
            not (package / "__init__.py").is_file()
            or not (upstream / "LICENSE").is_file()
        ):
            raise RuntimeError(
                f"Missing {name} sources. From a Git checkout, run "
                "'git submodule update --init --recursive' before building."
            )
        target = vendor / name
        files = {
            p.name: p.read_bytes()
            for p in package.glob("*.py")
            if p.name not in {"cli.py", "__main__.py"}
        }
        files["LICENSE"] = (upstream / "LICENSE").read_bytes()
        files["UPSTREAM.json"] = (json.dumps(pin, indent=2) + "\n").encode()
        if name == "apple_auth":
            files["apple-roots.pem"] = (package / "apple-roots.pem").read_bytes()
            files["THIRD_PARTY_NOTICES.md"] = (
                upstream / "THIRD_PARTY_NOTICES.md"
            ).read_bytes()
            files.update(
                (f"LICENSES/{p.name}", p.read_bytes())
                for p in (upstream / "LICENSES").glob("*.txt")
            )
            files["GAMDL_NOTICES.md"] = (
                root / "native/apple_auth/GAMDL_NOTICES.md"
            ).read_bytes()
        # Only these generated directories are owned by the staging step.
        # Remove stale modules when an upstream update drops or renames them.
        if target.exists():
            for path in target.rglob("*"):
                if path.is_file() and path.relative_to(target).as_posix() not in files:
                    path.unlink()
            for cache in target.rglob("__pycache__"):
                shutil.rmtree(cache)
        for filename, data in files.items():
            write(target / filename, data)


if __name__ == "__main__":
    stage(Path(__file__).resolve().parent.parent)
