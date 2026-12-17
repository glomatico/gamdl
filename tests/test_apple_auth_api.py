"""AppleMusicApi's Store device lifecycle, including login and failed restores."""

import asyncio
import base64
import json
import plistlib
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
from filelock import FileLock, Timeout

from gamdl._vendor.apple_auth import NativeError
from gamdl.api import (
    AppleMusicApi,
    AppleStoreError,
    GamdlAuthenticationError,
    GamdlTransportError,
)
from gamdl.api.apple_music.app import client as store


class StoreApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.state = Path(scratch.name) / "account.json"
        self.snapshot = json.dumps(
            {
                "kind": "apple-auth-state",
                "version": 1,
                "files": {
                    "store/adi.pb": base64.b64encode(b"fixture profile").decode(),
                    "store/identity.json": base64.b64encode(
                        json.dumps(
                            {
                                "version": 1,
                                "guid": "AABBCCDDEEFF",
                                "hardware_hash": "12" * 20,
                            }
                        ).encode()
                    ).decode(),
                },
            }
        ).encode()
        self.session = SimpleNamespace(
            protocol="android_music",
            account_id="12345",
            guid="AABBCCDDEEFF",
            user_agent="fixture-agent",
        )
        self.device = MagicMock()
        self.device.ready = AsyncMock()
        self.device.aclose = AsyncMock()
        self.device.serialize_state = AsyncMock(return_value=self.snapshot)
        self.device.load_store_session = AsyncMock(return_value=self.session)
        self.device.login_store = AsyncMock(return_value=self.session)
        self.device.store_headers = AsyncMock(
            return_value={"X-Apple-AMD-M": base64.b64encode(b"P" * 60).decode()}
        )
        self.issued = SimpleNamespace(
            status=200, body=b'{"music_token":"fixture-amp-token"}'
        )
        self.device.store_request = AsyncMock(return_value=self.issued)
        for mocked in (
            patch.object(store.AsyncDevice, "memory", return_value=self.device),
            patch.object(store, "store_library"),
            patch.object(store, "StoreTransport"),
            patch(
                "gamdl.api.apple_music.client.fetch_developer_token",
                return_value="fixture-assertion",
            ),
        ):
            mocked.start()
            self.addCleanup(mocked.stop)

        self.account_status = 200

        def account(request):
            self.assertEqual(request.url.host, "amp-api.music.apple.com")
            self.assertEqual(request.url.path, "/v1/me/account")
            self.assertEqual(
                request.headers["authorization"], "Bearer fixture-assertion"
            )
            self.assertEqual(
                request.headers["cookie"], "media-user-token=fixture-amp-token"
            )
            return httpx.Response(
                self.account_status,
                json={"meta": {"subscription": {"active": True, "storefront": "gb"}}},
            )

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(account))
        self.addAsyncCleanup(self.http.aclose)
        self.credentials = AsyncMock(
            return_value=(" email@example.invalid ", "password")
        )
        self.two_factor = AsyncMock(return_value=" 123456 ")

    async def open_api(self, **options):
        api = await AppleMusicApi.from_apple_auth(
            self.state,
            get_credentials=self.credentials,
            get_2fa_code=self.two_factor,
            client=self.http,
            **options,
        )
        self.addAsyncCleanup(api.aclose)
        return api

    def assert_locked(self):
        with self.assertRaises(Timeout):
            with FileLock(str(self.state) + ".lock", timeout=0):
                pass

    def assert_unlocked(self):
        with FileLock(str(self.state) + ".lock", timeout=0):
            pass

    async def test_restore_validates_account_without_prompts_and_closes_device(self):
        async with await self.open_api(language="en-GB") as api:
            self.assertTrue(api.active_subscription)
            self.assertEqual(api.storefront, "gb")
            self.assertEqual(api.language, "en-GB")
            self.assertNotIn("fixture", repr(api.credentials))
            self.assertTrue(api.supports_store_playback)
            self.device.aclose.assert_not_awaited()
            self.assert_locked()
        self.device.aclose.assert_awaited_once()
        self.assertEqual(self.state.read_bytes(), self.snapshot)
        self.assert_unlocked()
        self.assertFalse(self.http.is_closed)
        self.credentials.assert_not_awaited()
        self.two_factor.assert_not_awaited()
        self.device.login_store.assert_not_awaited()
        args, kwargs = self.device.store_request.await_args
        self.assertEqual(args, ("createMusicToken",))
        self.assertEqual(kwargs["method"], "POST")
        self.assertEqual(
            kwargs["headers"]["X-Apple-Requesting-Bundle-Version"], "fixture-agent"
        )
        body = json.loads(kwargs["body"])
        self.assertTrue(body.pop("tcc-acceptance-date").isdecimal())
        self.assertEqual(
            body, {"guid": "AABBCCDDEEFF", "assertion": "fixture-assertion"}
        )

    async def test_fresh_sign_in_prompts_only_when_apple_requests_verification(self):
        self.device.load_store_session.return_value = None
        async with await self.open_api() as api:
            self.assertEqual(api.storefront, "gb")
        self.credentials.assert_awaited_once()
        self.two_factor.assert_not_awaited()
        login = self.device.login_store.await_args.kwargs
        self.assertEqual(
            (login["email"], login["password"]), ("email@example.invalid", "password")
        )

        async def challenged(**kwargs):
            self.assertEqual(await kwargs["two_factor"](), "123456")
            return self.session

        self.device.login_store.side_effect = challenged
        self.device.load_store_session.reset_mock()
        self.device.load_store_session.return_value = self.session
        async with await self.open_api(sign_in_again=True, storefront="us") as api:
            self.assertEqual(api.storefront, "us")
        self.device.load_store_session.assert_not_awaited()
        self.two_factor.assert_awaited_once()

    async def test_one_saved_login_serves_amp_web_and_signed_store_requests(self):
        requests = []

        def response(request):
            requests.append(request)
            self.assertEqual(
                request.headers["authorization"], "Bearer fixture-assertion"
            )
            self.assertEqual(
                request.headers["cookie"], "media-user-token=fixture-amp-token"
            )
            return httpx.Response(
                200,
                json={"meta": {"subscription": {"active": True, "storefront": "gb"}}},
            )

        async with httpx.AsyncClient(transport=httpx.MockTransport(response)) as client:
            async with await AppleMusicApi.from_apple_auth(
                self.state, client=client, language="en-GB"
            ) as api:
                self.assertTrue(api.active_subscription)
                self.assertEqual(api.storefront, "gb")
                await api.get_song("111")
                await api.get_library_songs(limit=1)
                await api.get_assets("111")
                await api.get_webplayback("111")
                self.assertEqual(self.device.store_request.await_count, 1)
                self.assertEqual(
                    self.device.store_request.await_args.args, ("createMusicToken",)
                )
                self.device.store_request.reset_mock()
                self.device.store_request.return_value = SimpleNamespace(
                    status=200, body=b'{"songList":[{"songId":111}]}'
                )
                await api.get_playback("111")
                call = self.device.store_request.await_args
                self.assertEqual(call.args, ("subDownload",))
                self.assertNotIn("authorization", call.kwargs["headers"])
                self.assertNotIn("cookie", call.kwargs["headers"])
                self.assertIn("sbsync", plistlib.loads(call.kwargs["body"]))
                self.assert_locked()
            self.assertFalse(client.is_closed)
        self.assert_unlocked()
        self.device.load_store_session.assert_awaited_once()
        self.device.login_store.assert_not_awaited()
        self.assertEqual(
            [(r.url.host, r.url.path) for r in requests],
            [
                ("amp-api.music.apple.com", "/v1/me/account"),
                ("amp-api.music.apple.com", "/v1/catalog/gb/songs/111"),
                ("amp-api.music.apple.com", "/v1/me/library/songs"),
                ("amp-api.music.apple.com", "/v1/play/assets"),
                ("play.itunes.apple.com", "/WebObjects/MZPlay.woa/wa/webPlayback"),
            ],
        )
        self.assertEqual(
            json.loads(requests[-1].content),
            {"salableAdamId": "111", "language": "en-GB"},
        )

    async def test_saved_store_401_reauthenticates_at_most_once(self):
        expired = SimpleNamespace(status=401, body=b"private refusal")
        self.device.store_request.side_effect = [expired, self.issued]
        async with await self.open_api():
            pass
        self.device.login_store.assert_awaited_once()
        self.device.login_store.reset_mock()
        self.device.store_request.side_effect = [expired, expired]
        with self.assertRaisesRegex(AppleStoreError, "HTTP 401"):
            await self.open_api()
        self.device.login_store.assert_awaited_once()

    async def test_restore_failures_other_than_store_401_do_not_request_a_password(
        self,
    ):
        for response in (
            SimpleNamespace(status=403, body=b"private refusal"),
            SimpleNamespace(status=503, body=b"private failure"),
            SimpleNamespace(
                status=200,
                body=b'{"m-allowed":false,"customerMessage":"private message"}',
            ),
            SimpleNamespace(status=200, body=b"private malformed body"),
            SimpleNamespace(status=200, body=b'{"music_token":"private\\r\\nheader"}'),
        ):
            with self.subTest(status=response.status):
                self.device.store_request.return_value = response
                with self.assertRaises(AppleStoreError) as caught:
                    await self.open_api()
                self.assertNotIn("private", str(caught.exception))
                self.assert_unlocked()
        self.device.store_request.return_value = self.issued
        self.account_status = 401
        with self.assertRaises(GamdlAuthenticationError):
            await self.open_api()
        self.assert_unlocked()
        self.device.login_store.assert_not_awaited()
        self.credentials.assert_not_awaited()

    async def test_dispatch_uses_retained_login_fresh_proofs_and_explicit_lease(self):
        api = await self.open_api()
        self.device.store_request.reset_mock()
        replies = [{"songList": [{"songId": 111}]}, {"leaseDurationInSeconds": 120}]
        self.device.store_request.side_effect = [
            SimpleNamespace(status=200, body=plistlib.dumps(replies[0])),
            SimpleNamespace(status=200, body=json.dumps(replies[1]).encode()),
            SimpleNamespace(status=200, body=plistlib.dumps(replies[0])),
        ]
        self.assertEqual(await api.get_playback("111"), replies[0])
        self.assertEqual(self.device.store_request.await_count, 1)
        self.assertEqual(await api.start_playback_lease(), replies[1])
        await api.get_playback("111")
        documents = []
        for request in self.device.store_request.await_args_list:
            self.assertEqual(request.args, ("subDownload",))
            self.assertEqual(request.kwargs["method"], "POST")
            is_lease = request.kwargs["headers"]["Content-Type"] == "application/json"
            document = (json.loads if is_lease else plistlib.loads)(
                request.kwargs["body"]
            )
            self.assertEqual(len(base64.b64decode(document["sbsync"])), 708)
            documents.append(document)
        self.assertEqual(documents[0]["salableAdamId"], "111")
        self.assertEqual(documents[1]["action"], "lease-start")
        self.assertEqual(documents[0]["guid"], documents[2]["guid"])
        self.assertNotEqual(documents[0]["guid"], "AABBCCDDEEFF")
        self.assertNotEqual(documents[0]["sbsync"], documents[2]["sbsync"])
        self.device.store_headers.assert_awaited_once()
        self.device.login_store.assert_not_awaited()
        self.credentials.assert_not_awaited()
        await api.aclose()
        with self.assertRaisesRegex(AppleStoreError, "closed"):
            await api.get_playback("111")
        self.assert_unlocked()

    async def test_playback_refusal_distinguishes_offline_limit_from_other_denials(
        self,
    ):
        api = await self.open_api()
        self.device.store_request.reset_mock()
        self.device.store_request.side_effect = [
            SimpleNamespace(
                status=200,
                body=plistlib.dumps(
                    {
                        "m-allowed": False,
                        "failureType": "3058",
                        "errorMessageKey": "MZCommerce.SlotLimitReachedFuseOffline",
                        "customerMessage": "private account details",
                    }
                ),
            ),
            SimpleNamespace(
                status=200,
                body=b'{"m-allowed":false,"errorCode":-5000,"status":0,'
                b'"failureType":"3058 private","errorMessageKey":"MZCommerce.private"}',
            ),
        ]
        with self.assertRaises(AppleStoreError) as limit:
            await api.get_playback("111")
        self.assertIn("playback metadata", str(limit.exception))
        self.assertIn("failureType=3058", str(limit.exception))
        self.assertIn("offline device limit", str(limit.exception))
        self.assertNotIn("private", str(limit.exception))

        with self.assertRaises(AppleStoreError) as other:
            await api.get_playback("222")
        self.assertEqual(
            str(other.exception),
            "Store playback metadata request declined "
            "(HTTP 200, m-allowed=false, errorCode=-5000).",
        )
        self.assertEqual(self.device.store_request.await_count, 2)
        self.device.login_store.assert_not_awaited()

    async def test_lease_refusal_omits_untrusted_details_and_long_numbers(self):
        api = await self.open_api()
        self.device.store_request.return_value = SimpleNamespace(
            status=200,
            body=b'{"m-allowed":false,"failureType":"1234567890","status":true,'
            b'"customerMessage":"private","errorCode":"-1\\nprivate"}',
        )
        with self.assertRaises(AppleStoreError) as caught:
            await api.start_playback_lease()
        self.assertEqual(
            str(caught.exception),
            "Store playback lease request declined (HTTP 200, m-allowed=false).",
        )

    async def test_bad_dispatch_and_lease_responses_never_trigger_login(self):
        api = await self.open_api()
        for reply in (
            {},
            {"songList": []},
            {"songList": [{"songId": "222"}]},
            {"songList": [{"mp-hls-playlist-url": "https://private.invalid/"}]},
            {"m-allowed": False, "customerMessage": "private"},
            {"failureType": "private"},
            {"errorMessageKey": "MZFinance.NoFairplayTokenFailureKey"},
        ):
            self.device.store_request.return_value = SimpleNamespace(
                status=200, body=json.dumps(reply).encode()
            )
            with (
                self.subTest(reply=reply),
                self.assertRaises(AppleStoreError) as caught,
            ):
                await api.get_playback("111")
            self.assertNotIn("private", str(caught.exception))
        self.device.store_request.return_value = SimpleNamespace(status=401, body=b"")
        with self.assertRaises(AppleStoreError):
            await api.get_playback("111")
        for duration in (None, False, 0, -1, "120", float("inf"), float("nan")):
            self.device.store_request.return_value = SimpleNamespace(
                status=200,
                body=json.dumps({"leaseDurationInSeconds": duration}).encode(),
            )
            with self.subTest(duration=duration), self.assertRaises(AppleStoreError):
                await api.start_playback_lease()
        self.device.login_store.assert_not_awaited()
        self.credentials.assert_not_awaited()

    async def test_invalid_track_does_not_contact_store(self):
        api = await self.open_api()
        self.device.store_request.reset_mock()
        for track in ("i.library", "", "123\n", "1" * 21, 111, None):
            with self.subTest(track=track), self.assertRaises(ValueError):
                await api.get_playback(track)
        self.device.store_request.assert_not_awaited()

    async def test_requests_are_serialized_and_close_drains_before_unlock(self):
        api = await self.open_api()
        started, release = asyncio.Event(), asyncio.Event()
        calls = []

        async def dispatch(*_args, **kwargs):
            document = plistlib.loads(kwargs["body"])
            calls.append(document["salableAdamId"])
            started.set()
            await release.wait()
            return SimpleNamespace(
                status=200, body=plistlib.dumps({"songList": [{"songId": calls[-1]}]})
            )

        self.device.store_request.side_effect = dispatch
        first = asyncio.create_task(api.get_playback("111"))
        await started.wait()
        second = asyncio.create_task(api.get_playback("222"))
        await asyncio.sleep(0)
        self.assertEqual(calls, ["111"])
        release.set()
        await asyncio.gather(first, second)
        self.assertEqual(calls, ["111", "222"])

        closing, drained = asyncio.Event(), asyncio.Event()

        async def finish(*_args):
            closing.set()
            await drained.wait()

        self.device.aclose.side_effect = finish
        close = asyncio.create_task(api.aclose())
        await closing.wait()
        close.cancel()
        await asyncio.sleep(0)
        self.assertFalse(close.done())
        self.assert_locked()
        with self.assertRaisesRegex(AppleStoreError, "closed"):
            # Closing owns the request lock until the native device drains.
            drained.set()
            await api.get_playback("111")
        with self.assertRaises(asyncio.CancelledError):
            await close
        self.assert_unlocked()
        self.device.aclose.assert_awaited_once()

    async def test_other_auth_methods_have_no_store_playback(self):
        api = await AppleMusicApi._from_tokens(token="fixture", client=self.http)
        self.assertFalse(api.supports_store_playback)
        async with api:
            with self.assertRaises(GamdlAuthenticationError):
                await api.get_playback("111")
            with self.assertRaises(GamdlAuthenticationError):
                await api.start_playback_lease()

    async def test_cancelled_native_dispatch_keeps_lock_until_worker_drains(self):
        started, closing = asyncio.Event(), asyncio.Event()
        release = threading.Event()
        loop = asyncio.get_running_loop()

        def send(url, **_kwargs):
            if url == "createMusicToken":
                return self.issued
            loop.call_soon_threadsafe(started.set)
            if not release.wait(10):
                raise AssertionError("Native worker was not released")
            updated = json.loads(self.snapshot)
            updated["files"]["store-account-session.plist"] = base64.b64encode(
                b"updated cookies after cancellation"
            ).decode()
            self.snapshot = json.dumps(updated).encode()
            return SimpleNamespace(status=200, body=b'{"songList":[{"songId":111}]}')

        native = SimpleNamespace(
            store_session=self.session,
            store_request=send,
            store_headers=lambda: self.device.store_headers.return_value,
            serialize_state=lambda: self.snapshot,
            close=MagicMock(),
        )
        # Run the actual SDK worker queue/cancellation behavior against a
        # blocking synthetic native operation, without contacting Apple.
        device = store.AsyncDevice(in_memory=True, platform="android")
        device._device = native
        finish = device.serialize_state

        async def drain():
            closing.set()
            return await finish()

        device.serialize_state = drain
        store.AsyncDevice.memory.return_value = device
        api = await self.open_api()
        closing.clear()
        request = asyncio.create_task(api.get_playback("111"))
        try:
            await started.wait()
            closing.clear()
            request.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await request
            close = asyncio.create_task(api.aclose())
            await closing.wait()
            close.cancel()
            await asyncio.sleep(0)
            self.assertFalse(close.done())
            self.assert_locked()
            native.close.assert_not_called()
        finally:
            release.set()
        with self.assertRaises(asyncio.CancelledError):
            await close
        native.close.assert_called_once()
        self.assert_unlocked()
        self.assertEqual(self.state.read_bytes(), self.snapshot)
        self.assertEqual(
            base64.b64decode(
                json.loads(self.state.read_bytes())["files"][
                    "store-account-session.plist"
                ]
            ),
            b"updated cookies after cancellation",
        )

    async def test_cancelled_initialization_drains_native_worker_before_unlock(self):
        started, closing = asyncio.Event(), asyncio.Event()
        release = threading.Event()
        loop = asyncio.get_running_loop()
        native = SimpleNamespace(close=MagicMock())
        device = store.AsyncDevice(in_memory=True, platform="android")

        def initialize():
            loop.call_soon_threadsafe(started.set)
            if not release.wait(10):
                raise AssertionError("Native initialization was not released")
            device._device = native
            return native

        device._ensure_device = initialize
        finish = device.aclose

        async def drain():
            closing.set()
            await finish()

        device.aclose = drain
        store.AsyncDevice.memory.return_value = device
        opening = asyncio.create_task(self.open_api())
        try:
            await started.wait()
            opening.cancel()
            await closing.wait()
            opening.cancel()
            await asyncio.sleep(0)
            self.assertFalse(opening.done())
            self.assert_locked()
            native.close.assert_not_called()
        finally:
            release.set()
        with self.assertRaises(asyncio.CancelledError):
            await opening
        native.close.assert_called_once()
        self.assert_unlocked()
        self.credentials.assert_not_awaited()

    async def test_missing_session_without_callbacks_never_uses_native_stdin(self):
        self.device.load_store_session.return_value = None
        with self.assertRaisesRegex(AppleStoreError, "sign-in is required"):
            await AppleMusicApi.from_apple_auth(self.state, client=self.http)
        self.device.login_store.assert_not_awaited()
        self.device.store_request.assert_not_awaited()

    async def test_native_errors_never_include_raw_server_messages(self):
        for status, expected in (
            (4, GamdlTransportError),
            (5, AppleStoreError),
            (7, AppleStoreError),
        ):
            self.device.store_request.side_effect = NativeError(
                status, "private server details"
            )
            with self.subTest(status=status), self.assertRaises(expected) as caught:
                await self.open_api()
            self.assertNotIn("private", str(caught.exception))
            self.assertTrue(caught.exception.__suppress_context__)
        self.credentials.assert_not_awaited()
