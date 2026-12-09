"""Single-file SDK snapshots, lifetime locking and directory-state migration."""

from __future__ import annotations

import json
import os
import tempfile
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import TYPE_CHECKING

from filelock import FileLock, Timeout

from gamdl._vendor.apple_auth import NativeError

from ...exceptions import AppleStoreError

if TYPE_CHECKING:
    from gamdl._vendor.apple_auth import Library

_MAX_STATE_SIZE = 16 * 1024 * 1024  # SDK v0.1.3's snapshot limit.
_STATE_NAMES = (
    "identity.json",
    "adi.pb",
    "account-session.plist",
    "store-account-session.plist",
    "store/identity.json",
    "store/adi.pb",
)


def account_path(path: str | Path | None = None) -> Path:
    """Resolve a file or an old device directory to the new account file."""
    path = (
        Path(path).expanduser()
        if path is not None
        else Path.home() / ".gamdl" / "apple-auth.json"
    ).resolve()
    return path.with_name(path.name + ".json") if path.is_dir() else path


def _offline_transport(_request):
    raise AppleStoreError("Local account-state operations cannot contact Apple.")


class AccountState:
    """Store SDK-owned bytes; a separate, credential-free lock survives replaces."""

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = account_path(path)
        self._legacy = (
            self.path.with_suffix("") if self.path.suffix == ".json" else None
        )
        self._imported: tuple[str, ...] = ()

    @contextmanager
    def locked(self):
        with ExitStack() as stack:
            try:
                self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                stack.enter_context(
                    FileLock(str(self.path) + ".lock", timeout=0, mode=0o600)
                )
                if (
                    not self.path.exists()
                    and self._legacy is not None
                    and self._legacy.is_dir()
                ):
                    # Respect running pre-snapshot clients during migration, too.
                    stack.enter_context(
                        FileLock(
                            self._legacy / ".gamdl-probe.lock", timeout=0, mode=0o600
                        )
                    )
            except Timeout:
                raise AppleStoreError(
                    "Another process is using this Apple Account device."
                ) from None
            except OSError:
                raise AppleStoreError(
                    "Could not access the Apple Account file."
                ) from None
            yield self

    def load(self, library: Library) -> bytes | None:
        """Import a directory once; an existing snapshot always takes precedence."""
        try:
            if self.path.exists():
                with self.path.open("rb") as stream:
                    data = stream.read(_MAX_STATE_SIZE + 1)
                if not data or len(data) > _MAX_STATE_SIZE:
                    raise AppleStoreError("Invalid Apple Account file size.")
                return data
            if self._legacy is None or not self._legacy.is_dir():
                return None
            if not (self._legacy / "identity.json").is_file():
                if any((self._legacy / name).exists() for name in _STATE_NAMES):
                    raise AppleStoreError(
                        "The legacy Apple Account device is missing its identity."
                    )
                return None
            # Export through the SDK, without provisioning, sign-in or temporary
            # extraction. Unknown files are neither imported nor removed.
            with library.client(
                self._legacy, device_platform="android", transport=_offline_transport
            ) as client:
                data = client.serialize_state()
            self._imported = tuple(json.loads(data)["files"])
            return data
        except (OSError, NativeError):
            raise AppleStoreError(
                "Could not read the saved Apple Account state."
            ) from None

    def save(self, data: bytes) -> None:
        """Replace privately and durably before retiring any imported SDK records."""
        name = None
        try:
            fd, name = tempfile.mkstemp(
                prefix=f".{self.path.name}.", dir=self.path.parent
            )
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(name, self.path)
            if os.name == "posix":
                directory = os.open(self.path.parent, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    os.fsync(directory)
                finally:
                    os.close(directory)
        except OSError:
            raise AppleStoreError("Could not save the Apple Account file.") from None
        finally:
            if name is not None:
                Path(name).unlink(missing_ok=True)
        if self._imported:
            try:
                for record in self._imported:
                    if (
                        record in _STATE_NAMES
                        and not (self._legacy / record).parent.is_symlink()
                    ):
                        (self._legacy / record).unlink(missing_ok=True)
                self._imported = ()
            except OSError:
                raise AppleStoreError(
                    "The account file was saved, but legacy account data could not be removed."
                ) from None
            # Keep lock files in place: unlinking a held lock breaks exclusion.
            # An old directory may also contain unrelated user files.


def logout_account(path: str | Path | None, library: Library) -> bool:
    """Clear both SDK session slots, including Store cookies; retain provisioning."""
    with AccountState(path).locked() as state:
        data = state.load(library)
        if data is None:
            return False
        try:
            with library.client(
                initial_state=data,
                device_platform="android",
                transport=_offline_transport,
            ) as client:
                changed = any(
                    client.session_data(kind=kind) for kind in ("account", "store")
                )
                for kind in ("account", "store"):
                    client.set_session_data(b"", kind=kind)
                state.save(client.serialize_state())
            return changed
        except NativeError:
            raise AppleStoreError(
                "Could not read the saved Apple Account state."
            ) from None
