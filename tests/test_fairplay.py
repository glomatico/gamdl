"""Synthetic license server tests for the SDK/Kotone boundary and media adapter."""

import asyncio
import base64
import json
import struct
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from gamdl._vendor.kotone import ckc, container, session_key, tllv
from gamdl.api import AppleMusicApi, AppleStoreError, GamdlAuthenticationError
from gamdl.api.apple_music.app import drm
from gamdl.api.apple_music.app.client import AppleMusicStore
from gamdl.drm import ContentKey, Drm, DrmMetadataError, DRMInfo

from tests.test_bundled_kotone import make_certificate

KEY = b"test-content-key"
KEY_URI = "skd://example.invalid/catalog-key"


def slab(tag, value):
    padded = (len(value) + 15) // 16 * 16
    return struct.pack(">QII", tag, padded, len(value)) + value.ljust(padded, b"\0")


def license_reply(spc, private_key, *, wrong_echo=False):
    """Act as a test server: recover session material from the actual challenge."""
    parsed = container.parse_spc(spc, private_key=private_key)
    fields = {
        block["tag"]: block["value"]
        for block in tllv.parse_tllv_stream(parsed["plaintext_tllv"])
    }
    blob = fields[tllv.TAG_SESSION_KEY_R1]
    plain = container.aes128_cbc_decrypt_nopad(
        session_key.dfunc(fields[tllv.TAG_R2]), blob[:16], blob[16:]
    )
    sk, r1 = plain[:16], plain[36:80]
    payload = slab(ckc.TAG_R1, b"wrong-echo" if wrong_echo else r1) + slab(
        ckc.TAG_ENCRYPTED_CK, b"I" * 16 + container.aes128_ecb_encrypt(sk, KEY)
    )
    iv = b"C" * 16
    encrypted = container.aes128_cbc_encrypt_nopad(
        ckc.ckc_wrap_key(r1, fields[tllv.TAG_ANTI_REPLAY_SEED]), iv, payload
    )
    response = (
        struct.pack(">II", 1, 0) + iv + struct.pack(">I", len(encrypted)) + encrypted
    )
    return {"ckc": base64.b64encode(response).decode()}


class FairPlayTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.private_key, cls.certificate = make_certificate()

    async def asyncSetUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        state = Path(scratch.name) / "account.json"
        snapshot = json.dumps(
            {
                "files": {
                    "store/adi.pb": base64.b64encode(b"synthetic profile").decode(),
                    "store/identity.json": base64.b64encode(
                        json.dumps(
                            {
                                "version": 1,
                                "guid": "AABBCCDDEEFF",
                                "hardware_hash": "12" * 20,
                            }
                        ).encode()
                    ).decode(),
                }
            }
        ).encode()
        self.store = AppleMusicStore(state)
        self.store._session = SimpleNamespace(
            protocol="android_music",
            account_id="12345",
            guid="AABBCCDDEEFF",
            user_agent="fixture-agent",
        )
        self.requests = []
        self.wrong_echo = False
        self.reply_override = None

        async def request(url, **kwargs):
            self.assertEqual(url, drm.FPS_URL)
            self.assertEqual(kwargs["method"], "POST")
            body = json.loads(kwargs["body"])
            self.requests.append(body)
            self.assertEqual(body["adamId"], "12345")
            self.assertEqual(body["keyUri"], KEY_URI)
            reply = self.reply_override or license_reply(
                base64.b64decode(body["spc"]),
                self.private_key,
                wrong_echo=self.wrong_echo,
            )
            return SimpleNamespace(status=200, body=json.dumps(reply).encode())

        self.store._device = SimpleNamespace(
            serialize_state=AsyncMock(return_value=snapshot),
            store_headers=AsyncMock(
                return_value={"X-Apple-AMD-M": base64.b64encode(b"P" * 60).decode()}
            ),
            store_request=AsyncMock(side_effect=request),
        )
        certificate = patch.object(
            drm, "fetch_certificate", return_value=self.certificate
        )
        self.fetch = certificate.start()
        self.addCleanup(certificate.stop)
        self.addAsyncCleanup(self.store.aclose)

    async def test_real_challenges_round_trip_using_one_device_and_one_certificate(
        self,
    ):
        first, second = await asyncio.gather(
            self.store.get_fairplay_key("12345", KEY_URI),
            self.store.get_fairplay_key("12345", KEY_URI),
        )
        self.assertEqual(first, ContentKey(None, KEY))
        self.assertEqual(first, second)
        self.assertNotIn(KEY.decode(), repr(first))
        self.fetch.assert_awaited_once()
        self.store._device.store_headers.assert_awaited_once()
        self.assertEqual(self.requests[0]["guid"], self.requests[1]["guid"])
        self.assertEqual(self.requests[0]["guid"], self.store._playback.guid)
        self.assertNotEqual(self.requests[0]["spc"], self.requests[1]["spc"])
        self.assertEqual(self.requests[0]["offline"], "true")

    async def test_refusal_missing_ckc_and_bad_encoding_are_not_exposed_or_retried(
        self,
    ):
        for reply in (
            {"m-allowed": False, "failureType": 1234},
            {"status": 1, "customerMessage": "private-account-data"},
            {"status": 0},
            {"ckc": "private-account-data"},
            {"ckc": base64.b64encode(b"malformed").decode()},
        ):
            with self.subTest(reply=reply):
                self.reply_override = reply
                before = len(self.requests)
                with self.assertRaises(AppleStoreError) as failure:
                    await self.store.get_fairplay_key("12345", KEY_URI)
                if "failureType" in reply:
                    self.assertIn("license request declined", str(failure.exception))
                    self.assertIn("failureType=1234", str(failure.exception))
                self.assertNotIn("private-account-data", str(failure.exception))
                self.assertEqual(len(self.requests), before + 1)

    async def test_mismatched_challenge_echo_is_rejected(self):
        self.wrong_echo = True
        with self.assertRaisesRegex(AppleStoreError, "process the FairPlay license"):
            await self.store.get_fairplay_key("12345", KEY_URI)

    async def test_close_waits_for_in_flight_license_request(self):
        started, release = asyncio.Event(), asyncio.Event()
        original = self.store._device.store_request.side_effect

        async def pending(*args, **kwargs):
            started.set()
            await release.wait()
            return await original(*args, **kwargs)

        self.store._device.store_request.side_effect = pending
        request = asyncio.create_task(self.store.get_fairplay_key("12345", KEY_URI))
        await asyncio.wait_for(started.wait(), timeout=3)
        close = asyncio.create_task(self.store.aclose())
        await asyncio.sleep(0)
        self.assertFalse(close.done())
        release.set()
        self.assertEqual(await request, ContentKey(None, KEY))
        await close
        self.assertIsNone(self.store._device)

    async def test_cli_selects_fairplay_without_loading_an_external_device(self):
        from gamdl.cli.session import create_drm

        options = SimpleNamespace(
            drm_fallback="auto",
            disable_kotone=False,
            widevine_device_path=None,
            playready_device_path=None,
        )
        api = SimpleNamespace(supports_store_playback=True)
        with patch(
            "gamdl.drm.service._make_cdm",
            side_effect=AssertionError("FairPlay must not load an external device"),
        ):
            for device_path in (None, "", "/missing/legacy.wvd", "/missing/legacy.prd"):
                with self.subTest(device_path=device_path):
                    options.widevine_device_path = device_path
                    backend = await create_drm(options, api)
                    selected = backend.for_stream(
                        DRMInfo(fairplay_streaming=KEY_URI), song_hls=True
                    )
                    self.assertEqual(selected.backend.value, "fairplay")
                    self.assertIs(backend.license_provider, api)
                    self.assertEqual(options.widevine_device_path, device_path)

    async def test_automatic_backend_routes_song_hls_but_preserves_web_and_video(self):
        from gamdl.cli.session import create_drm
        from gamdl.drm import DRMInfo, DrmBackend

        api = SimpleNamespace(supports_store_playback=True)
        drm = await create_drm(
            SimpleNamespace(
                drm_fallback="auto",
                disable_kotone=False,
                widevine_device_path=None,
                playready_device_path=None,
            ),
            api,
        )
        mixed = DRMInfo(
            fairplay_streaming=KEY_URI,
            widevine_pssh=b"fixture",
            widevine_uri="data:fixture",
            encryption_method="SAMPLE-AES",
        )
        self.assertEqual(
            drm.for_stream(mixed, song_hls=True).backend, DrmBackend.FAIRPLAY
        )
        self.assertIs(drm.for_stream(mixed, song_hls=False), drm)
        self.assertEqual(drm.backend, DrmBackend.WIDEVINE)
        web = DRMInfo(widevine_pssh=b"fixture", widevine_uri="data:fixture")
        self.assertIs(drm.for_stream(web, song_hls=False), drm)
        self.assertIsNone(drm._cdm)  # Selecting a backend does not open a CDM.

    async def test_closed_and_invalid_requests_do_not_contact_apple(self):
        for track, uri in (
            ("i.library", KEY_URI),
            ("0", KEY_URI),
            (str(2**64), KEY_URI),
            ("12345", "https://example.invalid"),
            ("12345", "skd://bad\nuri"),
        ):
            with self.subTest(track=track, uri=uri):
                with self.assertRaises(ValueError):
                    await self.store.get_fairplay_key(track, uri)
        await self.store.aclose()
        with self.assertRaisesRegex(AppleStoreError, "closed"):
            await self.store.get_fairplay_key("12345", KEY_URI)
        self.fetch.assert_not_awaited()
        self.assertFalse(self.requests)

    async def test_media_adapter_needs_no_cdm_and_preserves_library_restriction(self):
        provider = SimpleNamespace(
            get_fairplay_key=AsyncMock(return_value=ContentKey(None, KEY))
        )
        backend = Drm.from_fairplay(provider)
        info = DRMInfo(fairplay_streaming=KEY_URI, encryption_method="SAMPLE-AES")
        with patch("gamdl.drm.service._make_cdm", side_effect=AssertionError):
            self.assertTrue(backend.has_signaling(info))
            self.assertIsNone(await backend.get_device_security_level())
            self.assertEqual(
                await backend.get_keys(media_id="12345", drm_info=info),
                ContentKey(None, KEY),
            )
            self.assertIsNone(
                await backend.get_keys(media_id="12345", drm_info=DRMInfo())
            )
            with self.assertRaises(DrmMetadataError):
                await backend.get_keys(media_id="12345", drm_info=info, is_library=True)
        provider.get_fairplay_key.assert_awaited_once_with("12345", KEY_URI)

    async def test_facade_requires_sdk_login(self):
        api = AppleMusicApi(None, None, "us", "en-US")
        with self.assertRaises(GamdlAuthenticationError):
            await api.get_fairplay_key("12345", KEY_URI)
        api._store = self.store
        self.assertEqual(
            await api.get_fairplay_key("12345", KEY_URI), ContentKey(None, KEY)
        )

    def test_challenge_repr_and_invalid_certificate_errors_are_safe(self):
        challenge = drm.build_challenge(self.certificate, "12345", KEY_URI)
        self.assertEqual(repr(challenge), "FairPlayChallenge(<redacted>)")
        with self.assertRaisesRegex(
            AppleStoreError, "construct the FairPlay challenge"
        ):
            drm.build_challenge(b"private-invalid-certificate", "12345", KEY_URI)
