"""Private Kotone adapter for Store FairPlay challenges and content keys."""

from __future__ import annotations

import base64
import binascii
import os
import re
from dataclasses import dataclass

from gamdl._vendor.kotone import ckc, generator, tllv
from gamdl.drm.models import ContentKey
from gamdl.transport.public import PublicTransport, PublicTransportError

from ...exceptions import AppleStoreError

FPS_URL = "https://play.itunes.apple.com/WebObjects/MZPlay.woa/music/fps"
FPS_CERTIFICATE_URL = "https://s.mzstatic.com/skdtool_2021_certbundle.bin"
_MAX_CKC = 1024 * 1024


def validate_request(track_id: str, key_uri: str) -> None:
    if (
        not isinstance(track_id, str)
        or not re.fullmatch(r"[0-9]{1,20}", track_id)
        or not 0 < int(track_id) < 2**64
    ):
        raise ValueError("FairPlay requires a numeric catalog media ID")
    if (
        not isinstance(key_uri, str)
        or not key_uri.startswith("skd://")
        or not len("skd://") < len(key_uri) <= 8192
        or not key_uri.isascii()
        or not key_uri.isprintable()
    ):
        raise ValueError("FairPlay requires a valid SKD key URI")


async def fetch_certificate() -> bytes:
    # Fetch the public certificate without account headers or SDK cookies.
    try:
        data = await PublicTransport().fetch(FPS_CERTIFICATE_URL)
    except PublicTransportError:
        raise AppleStoreError("Could not retrieve the FairPlay certificate.") from None
    if not data or len(data) > 64 * 1024:
        raise AppleStoreError("Invalid FairPlay certificate response.")
    return data


@dataclass(frozen=True, repr=False)
class FairPlayChallenge:
    data: bytes
    session_key: bytes
    r1: bytes
    anti_replay_seed: bytes

    def __repr__(self) -> str:
        return "FairPlayChallenge(<redacted>)"

    def content_key(self, reply: dict) -> ContentKey:
        encoded = reply.get("ckc")
        if not isinstance(encoded, str) or not 0 < len(encoded) <= _MAX_CKC * 4 // 3:
            raise AppleStoreError("Store did not return a valid FairPlay license.")
        try:
            message = ckc.parse_ckc(base64.b64decode(encoded, validate=True))
            if message.version != 1:
                raise ValueError("Unsupported FairPlay license version")
            key = ckc.unwrap_ckc(
                message,
                r1=self.r1,
                anti_replay_seed=self.anti_replay_seed,
                sk=self.session_key,
            )
        except (ValueError, binascii.Error, ckc.CkcError):
            # Upstream error details can contain license/key material.
            raise AppleStoreError("Could not process the FairPlay license.") from None
        # FairPlay binds the license to the SKD URI/challenge, not an MP4 KID.
        # The MP4 supplies the CBCS sample IVs and the prefetch description map.
        return ContentKey(kid=None, key=key.key)


def build_challenge(
    certificate: bytes, track_id: str, key_uri: str
) -> FairPlayChallenge:
    validate_request(track_id, key_uri)
    session_key, r1 = os.urandom(16), os.urandom(44)
    try:
        result = generator.generate(
            generator.SpcRequest(
                cert_der=certificate,
                key_uri=key_uri,
                adam_id=int(track_id),
                sk=session_key,
                r1=r1,
            )
        )
        seeds = [
            block["value"]
            for block in tllv.parse_tllv_stream(result.tllv)
            if block["tag"] == tllv.TAG_ANTI_REPLAY_SEED
        ]
        if len(seeds) != 1 or len(seeds[0]) != 16:
            raise ValueError
    except (ValueError, RuntimeError):
        raise AppleStoreError("Could not construct the FairPlay challenge.") from None
    return FairPlayChallenge(result.data, session_key, r1, seeds[0])
