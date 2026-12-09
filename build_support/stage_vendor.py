"""Stage pinned submodule sources without Git, downloads or external patch tools.

Run this before invoking maturin directly. PEP 517/660 builds call it through
backend.py, including when rebuilding an unpacked source distribution.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path


def replace_once(text: str, before: str, after: str) -> str:
    if text.count(before) != 1:
        raise RuntimeError("Pinned apple-auth source no longer matches its adaptation")
    return text.replace(before, after, 1)


def adapt_native(text: str) -> str:
    """Keep upstream C ABI signatures; bind addresses from Gamdl's static SDK."""
    start = text.index("        self.path = ", text.index("class Library:"))
    end = text.index("        handle = c.c_void_p", start)
    text = (
        text[:start]
        + """        if path is None:
            from gamdl import _native
            from types import SimpleNamespace
            self.path = Path(_native.__file__)
            self.dependency_directories = []
            self._dll_directories = []
            self._native = SimpleNamespace(**{
                name: c.CFUNCTYPE(c.c_int)(address)
                for name, address in _native.apple_auth_symbols()
            })
        else:
            self.path = Path(path).expanduser().resolve()
            if not self.path.is_file():
                raise FileNotFoundError(self.path)
            self.dependency_directories = _dependency_directories(self.path, dll_directories)
            self._dll_directories = [os.add_dll_directory(str(path)) for path in self.dependency_directories] if sys.platform == "win32" else []
            self._native = c.CDLL(str(self.path))
"""
        + text[end:]
    )
    # The upstream collector grows per request and retains endpoint paths.
    # Disable it for the lifetime of a Gamdl Store client.
    start = text.index("        def observe(")
    end = text.index("        def current_time(", start)
    text = text[:start] + text[end:]
    for before, after in (
        ("from urllib.parse import urlsplit\n", ""),
        ("HttpResponse, HttpTiming,", "HttpResponse,"),
        ("        self.http_timings = []\n", ""),
        ("        self.http_timings: list[HttpTiming] = []\n", ""),
        ("_Observer(observe)", "_Observer()"),
    ):
        text = replace_once(text, before, after)
    return text.rstrip() + "\n"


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
            files["native.py"] = adapt_native(files["native.py"].decode()).encode()
            files["async_device.py"] = replace_once(
                files["async_device.py"].decode(),
                "from apple_auth import ",
                "from . import ",
            ).encode()
            files["THIRD_PARTY_NOTICES.md"] = (
                upstream / "THIRD_PARTY_NOTICES.md"
            ).read_bytes()
            files.update(
                (f"LICENSES/{p.name}", p.read_bytes())
                for p in (upstream / "LICENSES").glob("*.txt")
            )
            for filename in ("apple-roots.pem", "GAMDL_NOTICES.md"):
                files[filename] = (root / "native/apple_auth" / filename).read_bytes()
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
