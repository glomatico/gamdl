"""Apple Account device lifecycle, AMP token exchange and signed Store playback."""

from __future__ import annotations

import asyncio
import base64
import json
import math
import plistlib
import re
import time
from collections.abc import Awaitable, Callable
from contextlib import AsyncExitStack, contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any
from xml.parsers.expat import ExpatError

from gamdl._vendor.apple_auth import AsyncDevice, NativeError

from ...auth import (
    CredentialsPrompt,
    TwoFactorPrompt,
    invoke_prompt,
)
from ...constants import APPLE_MUSIC_WEBPLAYBACK_URL
from ...exceptions import AppleStoreError, GamdlTransportError
from ..credentials import AppleMusicCredentials
from . import drm
from .playback import LEASE_SYNC, TRACK_SYNC, StorePlayback
from .state import AccountState
from .transport import StoreTransport

if TYPE_CHECKING:
    from gamdl._vendor.apple_auth import HttpResponse, Library, StoreSession
    from gamdl.drm.models import ContentKey

_MISSING_FAIRPLAY_TOKEN = "MZFinance.NoFairplayTokenFailureKey"
_OFFLINE_SLOT_LIMIT = "MZCommerce.SlotLimitReachedFuseOffline"


def store_library() -> Library:
    try:
        from gamdl import _native
        from gamdl._vendor.apple_auth import Library, __version__

        library = Library.from_symbols(
            _native.apple_auth_symbols(), collect_http_timings=False
        )
        if library.version == __version__ and library.features.get("store_protocols"):
            return library
    except (ImportError, OSError, AttributeError, RuntimeError, ValueError):
        pass
    raise AppleStoreError(
        "The bundled Apple Account client is unavailable. Reinstall or rebuild Gamdl."
    )


async def sign_in(
    device: AsyncDevice,
    get_credentials: CredentialsPrompt | None,
    get_2fa_code: TwoFactorPrompt | None,
) -> StoreSession:
    if get_credentials is None:
        raise AppleStoreError("Apple Account sign-in is required.")
    email, password = await invoke_prompt(get_credentials)
    if not email.strip() or not password:
        raise AppleStoreError("An Apple Account email and password are required.")

    async def verification_code() -> str:
        if get_2fa_code is None:
            raise AppleStoreError("Apple requested a verification code.")
        code = (await invoke_prompt(get_2fa_code)).strip()
        if not code:
            raise AppleStoreError("An Apple verification code is required.")
        return code

    return await device.login_store(
        email=email.strip(), password=password, two_factor=verification_code
    )


def store_request_fields(session: StoreSession) -> tuple[str, str]:
    if session.protocol != "android_music":
        raise AppleStoreError("An Android Music Store session is required.")
    guid = session.guid
    user_agent = session.user_agent or session.headers(APPLE_MUSIC_WEBPLAYBACK_URL).get(
        "User-Agent"
    )
    if (
        not isinstance(guid, str)
        or not guid
        or not isinstance(user_agent, str)
        or not user_agent
    ):
        raise AppleStoreError(
            "The saved Store session is missing its device information."
        )
    return guid, user_agent


def store_document(response: HttpResponse, *, operation: str) -> dict:
    status = response.status
    if status != 200:
        raise AppleStoreError(f"Store returned HTTP {status:d}", status_code=status)
    try:
        body = response.body
        reply = (
            json.loads(body) if body.lstrip().startswith(b"{") else plistlib.loads(body)
        )
    except (ValueError, plistlib.InvalidFileException, ExpatError):
        raise AppleStoreError("Store returned an invalid document.") from None
    if not isinstance(reply, dict):
        raise AppleStoreError("Store returned an unexpected document.")
    # Only recognize exact localization keys. Never repeat Apple's free-form
    # messages or arbitrary identifiers, which can contain account details.
    if (
        reply.get("customerMessage") == f"{_MISSING_FAIRPLAY_TOKEN}_message"
        or reply.get("errorMessageKey") == _MISSING_FAIRPLAY_TOKEN
    ):
        raise AppleStoreError(
            f"Store reported a missing FairPlay token (HTTP 200, {_MISSING_FAIRPLAY_TOKEN}).",
            status_code=status,
        )
    declined = reply.get("m-allowed") is False
    failures = {
        key: reply[key]
        for key in ("failureType", "errorCode", "status")
        if reply.get(key) not in (None, "", 0, "0")
    }
    if declined or failures:
        details = ["HTTP 200"]
        if declined:
            details.append("m-allowed=false")
        for key, value in failures.items():
            if isinstance(value, (int, str)) and re.fullmatch(
                r"-?[1-9][0-9]{0,4}", str(value)
            ):
                details.append(f"{key}={value}")
        reason = "declined" if declined else "failed"
        message = f"Store {operation} request {reason} ({', '.join(details)})."
        if (
            reply.get("errorMessageKey") == _OFFLINE_SLOT_LIMIT
            or reply.get("customerMessage") == f"{_OFFLINE_SLOT_LIMIT}_message"
        ):
            message += (
                " Apple reported an offline device limit."
                " Check your authorizations in Apple Music."
            )
        raise AppleStoreError(message)
    return reply


async def exchange_music_token(
    device: AsyncDevice, session: StoreSession, developer_token: str
) -> str:
    guid, user_agent = store_request_fields(session)
    response = await device.store_request(
        "createMusicToken",
        method="POST",
        headers={
            "Accept": "application/json",
            "Content-Type": "application/json; charset=UTF-8",
            "X-Apple-Requesting-Bundle-Id": "com.apple.android.music",
            "X-Apple-Requesting-Bundle-Version": user_agent,
        },
        body=json.dumps(
            {
                "guid": guid,
                "assertion": developer_token,
                "tcc-acceptance-date": str(time.time_ns() // 1_000_000),
            }
        ).encode(),
    )
    reply = store_document(response, operation="music token")
    token = reply.get("music_token") or reply.get("token")
    if not isinstance(token, str) or not token:
        raise AppleStoreError("Store did not issue a music token.")
    if not token.isascii() or not token.isprintable() or ";" in token or " " in token:
        raise AppleStoreError("Store returned an invalid music token.")
    return token


@contextmanager
def store_errors():
    try:
        yield
    except NativeError as error:
        # Native messages can include server-supplied account details.
        if error.status == 4:
            raise GamdlTransportError(
                "Could not connect to the Apple Store.", service="apple_store"
            ) from None
        if error.status == 5:
            raise AppleStoreError("Apple Store authentication was rejected.") from None
        raise AppleStoreError(
            f"Apple Account device request failed (native status {error.status:d})."
        ) from None


class AppleMusicStore:
    """Own one SDK device and serialize its authenticated playback requests."""

    def __init__(self, state_path: Path) -> None:
        self._state = AccountState(state_path)
        self._stack = AsyncExitStack()
        self._lock = asyncio.Lock()
        self._device: AsyncDevice | None = None
        self._session: StoreSession | None = None
        self._playback: StorePlayback | None = None
        self._certificate: bytes | None = None
        self._close_task: asyncio.Task[None] | None = None
        self.credentials: AppleMusicCredentials

    @classmethod
    async def create(
        cls,
        state_path: Path,
        *,
        get_developer_token: Callable[[], Awaitable[str]],
        get_credentials: CredentialsPrompt | None,
        get_2fa_code: TwoFactorPrompt | None,
        sign_in_again: bool,
    ) -> AppleMusicStore:
        library = store_library()
        store = cls(state_path)
        try:
            store._stack.enter_context(store._state.locked())
            initial_state = store._state.load(library)
            transport = StoreTransport()
            store._stack.callback(transport.close)
            with store_errors():
                device = AsyncDevice.memory(
                    platform="android",
                    initial_state=initial_state,
                    library=library,
                    transport=transport,
                )
                # Register cleanup before starting lazy native initialization.
                # Even cancellation during ready() must drain its worker before
                # releasing the transport and the account-file lock.
                store._stack.push_async_callback(store._close_device, device)
                await device.ready()
                store._device = device
                await store._checkpoint()
                saved = None if sign_in_again else await device.load_store_session()
                session = saved or await sign_in(device, get_credentials, get_2fa_code)
                await store._checkpoint()
                developer_token = await get_developer_token()
                try:
                    token = await exchange_music_token(device, session, developer_token)
                except AppleStoreError as error:
                    # Only a 401 from the credential exchange warrants a new
                    # login. Playback/subscription refusals and outages do not.
                    if (
                        saved is None
                        or error.status_code != 401
                        or get_credentials is None
                    ):
                        raise
                    session = await sign_in(device, get_credentials, get_2fa_code)
                    token = await exchange_music_token(device, session, developer_token)
                await store._checkpoint()
                store._session = session
                store.credentials = AppleMusicCredentials(developer_token, token)
            return store
        except BaseException:
            await store.aclose()
            raise

    async def _checkpoint(self) -> None:
        # SDK snapshots include cookies changed by Store requests. Atomic writes
        # are synchronous so cancellation cannot release the lock mid-replace.
        self._state.save(await self._device.serialize_state())

    async def _close_device(self, device: AsyncDevice) -> None:
        try:
            if self._device is device:
                # Queued behind any cancelled native request; retain its updates
                # even if the caller never received the response.
                await self._checkpoint()
        finally:
            await device.aclose()

    async def aclose(self) -> None:
        if self._close_task is None:
            self._close_task = asyncio.create_task(self._close())
        try:
            await asyncio.shield(self._close_task)
        except asyncio.CancelledError:
            # The SDK may still be saving cookies on its worker thread. Keep
            # both the transport and account lock until that worker drains.
            while not self._close_task.done():
                try:
                    await asyncio.shield(self._close_task)
                except asyncio.CancelledError:
                    continue
                except BaseException:
                    break
            if not self._close_task.cancelled():
                self._close_task.exception()
            raise

    async def _close(self) -> None:
        async with self._lock:
            try:
                with store_errors():
                    await self._stack.aclose()
            finally:
                self._device = None
                self._session = None
                self._playback = None
                self._certificate = None

    def _require_open(self) -> None:
        if (
            self._close_task is not None
            or self._device is None
            or self._session is None
        ):
            raise AppleStoreError("The Apple Store client is closed.")

    async def _playback_identity(self) -> StorePlayback:
        if self._playback is None:
            guid, _ = store_request_fields(self._session)
            self._playback = StorePlayback.from_device(
                await self._device.serialize_state(),
                guid,
                self._session.account_id,
                await self._device.store_headers(),
            )
        return self._playback

    async def get_fairplay_key(self, track_id: str, key_uri: str) -> ContentKey:
        """Acquire one key with the same SDK device as Store playback."""
        drm.validate_request(track_id, key_uri)
        async with self._lock:
            self._require_open()
            with store_errors():
                playback = await self._playback_identity()
                if self._certificate is None:
                    self._certificate = await drm.fetch_certificate()
                challenge = await asyncio.to_thread(
                    drm.build_challenge, self._certificate, track_id, key_uri
                )
                response = await self._device.store_request(
                    drm.FPS_URL,
                    method="POST",
                    headers={
                        "Content-Type": "application/json",
                        "Accept": "application/json",
                    },
                    body=json.dumps(
                        {
                            "guid": playback.guid,
                            "offline": "true",
                            "adamId": track_id,
                            "spc": base64.b64encode(challenge.data).decode("ascii"),
                            "keyUri": key_uri,
                        }
                    ).encode(),
                )
                await self._checkpoint()
                return challenge.content_key(
                    store_document(response, operation="license")
                )

    async def _dispatch(
        self, document: dict[str, Any], *, sync_type: int
    ) -> dict[str, Any]:
        async with self._lock:
            self._require_open()
            with store_errors():
                playback = await self._playback_identity()
                document = {
                    **document,
                    "guid": playback.guid,
                    "sbsync": playback.packet(sync_type),
                }
                lease = sync_type == LEASE_SYNC
                response = await self._device.store_request(
                    "subDownload",
                    method="POST",
                    headers={
                        "Content-Type": "application/json"
                        if lease
                        else "application/x-apple-plist",
                        "Accept": "*/*",
                    },
                    body=json.dumps(document).encode()
                    if lease
                    else plistlib.dumps(document),
                )
                await self._checkpoint()
                return store_document(
                    response,
                    operation="playback lease" if lease else "playback metadata",
                )

    async def get_playback(self, track_id: str) -> dict[str, Any]:
        if not isinstance(track_id, str) or not re.fullmatch(r"[0-9]{1,20}", track_id):
            raise ValueError("Store playback requires a numeric catalog song ID")
        reply = await self._dispatch(
            {
                "salableAdamId": track_id,
                "price": "0",
                "pricingParameters": "SUBS",
                "productType": "S",
            },
            sync_type=TRACK_SYNC,
        )
        songs = reply.get("songList")
        if not isinstance(songs, list) or not any(
            isinstance(song, dict) and str(song.get("songId")) == track_id
            for song in songs
        ):
            raise AppleStoreError("Store playback did not include the requested song.")
        return reply

    async def start_playback_lease(self) -> dict[str, Any]:
        reply = await self._dispatch({"action": "lease-start"}, sync_type=LEASE_SYNC)
        duration = reply.get("leaseDurationInSeconds")
        if type(duration) not in (int, float) or not 1 <= duration < math.inf:
            raise AppleStoreError(
                "Store did not grant a valid playback lease duration."
            )
        return reply
