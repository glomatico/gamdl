"""Bind native playback proofs to the saved Apple Account device."""

from __future__ import annotations

import base64
import hashlib
import json
from dataclasses import dataclass

from ...exceptions import AppleStoreError

TRACK_SYNC = 302
LEASE_SYNC = 308


@dataclass(frozen=True, repr=False)
class StorePlayback:
    """Keep playback inputs in memory, separate from the SDK's Store GUID."""

    guid: str
    account_id: int
    profile_data: bytes

    @classmethod
    def from_device(
        cls,
        snapshot: bytes,
        store_guid: str,
        account_id: str,
        headers: dict[str, str],
    ) -> StorePlayback:
        try:
            # SDK v0.1.3 has no playback identity API. Derive one from its
            # existing device binding, retaining the native login GUID.
            files = json.loads(snapshot)["files"]
            if not files.get("store/adi.pb"):
                raise AppleStoreError("The saved Store profile is missing.")
            identity = json.loads(
                base64.b64decode(files["store/identity.json"], validate=True)
            )
            if (
                not isinstance(identity, dict)
                or identity.get("version") != 1
                or identity.get("guid") != store_guid
            ):
                raise AppleStoreError("Store identity does not match the saved login.")
            hardware = bytes.fromhex(identity["hardware_hash"])
            if len(hardware) != 20:
                raise AppleStoreError("Invalid Store hardware binding.")
            dsid = int(account_id)
            if not 0 < dsid < 2**64:
                raise AppleStoreError("Invalid Store account identifier.")
            machine = hashlib.sha256(b"gamdl:store-playback:v1\0" + hardware).digest()[
                :18
            ]
            guid = ".".join([machine.hex(), *(["0" * 14] * 5)])
            profile_data = base64.b64decode(headers["X-Apple-AMD-M"], validate=True)
            if len(profile_data) != 60:
                raise AppleStoreError("Unexpected Store machine header.")
            return cls(guid, dsid, profile_data)
        except AppleStoreError:
            raise
        except Exception:
            raise AppleStoreError(
                "Could not read the Store playback identity."
            ) from None

    def packet(self, sync_type: int) -> str:
        if sync_type not in (TRACK_SYNC, LEASE_SYNC):
            raise ValueError("Expected a track or lease sync type")
        try:
            from gamdl import _native

            packet = _native.store_playback_proof(
                self.account_id,
                bytes.fromhex(self.guid.split(".", 1)[0]),
                self.profile_data,
                sync_type,
            )
        except Exception:
            raise AppleStoreError("Could not create a Store playback proof.") from None
        if not isinstance(packet, bytes) or len(packet) != 708:
            raise AppleStoreError("Unexpected Store playback packet.")
        return base64.b64encode(packet).decode("ascii")
