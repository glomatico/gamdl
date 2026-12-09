"""Public Apple Music facade coordinating AMP, browser and native App APIs."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import httpx

from gamdl.transport import ApiHttpClient, RequestPacer
from gamdl.drm.models import ContentKey

from ..auth import (
    CredentialsPrompt,
    TwoFactorPrompt,
)
from ..exceptions import GamdlAuthenticationError
from .amp import AmpEndpoints
from .amp.account import get_account_info
from .app import AppleMusicStore
from .app.client import store_library
from .app.state import account_path, logout_account
from .credentials import AppleMusicCredentials
from .web import WebEndpoints
from .web.auth import fetch_developer_token


class AppleMusicApi(AmpEndpoints, WebEndpoints):
    """Access Apple Music catalog, library, search, and playback endpoints.

    Endpoint methods return the unmodified JSON response as a dictionary.
    ``iter_*`` methods instead yield individual resource dictionaries, fetching
    additional pages on demand. API calls are not made until an iterator is
    consumed.

    Create authenticated instances with ``from_apple_auth()``.
    Use them as asynchronous context managers to release
    internally owned connections. Injected HTTPX clients remain caller-owned.
    """

    def __init__(
        self,
        http: ApiHttpClient,
        credentials: AppleMusicCredentials,
        storefront: str,
        language: str,
        account_info: dict[str, Any] | None = None,
    ) -> None:
        self.http = http
        self.credentials = credentials
        self.storefront = storefront.lower()
        self.language = language
        self.account_info = account_info
        self._store: AppleMusicStore | None = None

    async def __aenter__(self) -> AppleMusicApi:
        return self

    async def __aexit__(self, *_exc: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        """Release the Store device and internally owned HTTP connections."""
        try:
            if self._store is not None:
                await self._store.aclose()
        finally:
            await self.http.aclose()

    @property
    def supports_store_playback(self) -> bool:
        """Whether this client was created with an Apple Account Store session."""
        return self._store is not None

    @classmethod
    async def _from_tokens(
        cls,
        *,
        storefront: str | None = None,
        language: str = "en-US",
        token: str | None = None,
        media_user_token: str | None = None,
        client: httpx.AsyncClient | None = None,
        pacer: RequestPacer | None = None,
    ) -> AppleMusicApi:
        """Build AMP/Web transports from internally obtained credentials.

        Args:
            storefront: Two-letter country code. Defaults to the authenticated
                account's storefront when available, otherwise ``"us"``.
            language: Language tag used for web playback requests.
            token: Apple Music developer token. If omitted, attempt to extract
                one from Apple's web player.
            media_user_token: Optional authenticated user's token. When given,
                validate it with the account endpoint during creation.
            client: Optional externally managed HTTPX client, useful for tests.
                The caller is responsible for closing this client.
            pacer: Optional shared limiter for serializing Apple API requests.

        Returns:
            An initialized API instance, suitable for ``async with``.

        Raises:
            GamdlApiError: If token discovery or account validation fails.
        """
        http = ApiHttpClient("apple_music", client=client, pacer=pacer)
        try:
            token = token or await fetch_developer_token(http)
            credentials = AppleMusicCredentials(token, media_user_token)
            account_info = None
            if media_user_token:
                account_info = await get_account_info(http, credentials)

            detected_storefront = (
                (account_info or {})
                .get("meta", {})
                .get("subscription", {})
                .get("storefront")
            )
            return cls(
                http,
                credentials,
                storefront or detected_storefront or "us",
                language,
                account_info,
            )
        except BaseException:
            await http.aclose()
            raise

    @classmethod
    async def from_apple_auth(
        cls,
        state_path: str | Path | None = None,
        *,
        get_credentials: CredentialsPrompt | None = None,
        get_2fa_code: TwoFactorPrompt | None = None,
        sign_in_again: bool = False,
        storefront: str | None = None,
        language: str = "en-US",
        client: httpx.AsyncClient | None = None,
        pacer: RequestPacer | None = None,
    ) -> AppleMusicApi:
        """Use a local Android Store device for authenticated Apple Music requests.

        Defaults to ``~/.gamdl/apple-auth.json``. Old directories are imported
        once into an adjacent ``.json`` file. With no callbacks this only uses a
        saved login. A fresh login or an expired Store credential can request
        email/password; Apple decides whether to invoke the verification callback.
        ``sign_in_again`` explicitly requests a fresh login on the same device.
        SDK snapshots persist the device and Store account in one private file.
        The exchanged AMP credentials stay
        in memory and are validated with the account endpoint on every open.
        The device remains exclusively locked until :meth:`aclose`; playback
        requests reuse that native session and never prompt for another login.
        """
        state = account_path(state_path)
        store = None
        try:
            async with ApiHttpClient("apple_music", client=client, pacer=pacer) as http:
                store = await AppleMusicStore.create(
                    state,
                    get_developer_token=lambda: fetch_developer_token(http),
                    get_credentials=get_credentials,
                    get_2fa_code=get_2fa_code,
                    sign_in_again=sign_in_again,
                )
            api = await cls._from_tokens(
                token=store.credentials.developer_token,
                media_user_token=store.credentials.media_user_token,
                storefront=storefront,
                language=language,
                client=client,
                pacer=pacer,
            )
            api._store = store
            return api
        except BaseException:
            if store is not None:
                await store.aclose()
            raise

    create = from_apple_auth

    @staticmethod
    async def logout_apple_auth(state_path: str | Path | None = None) -> bool:
        """Remove local account sessions/cookies, retaining device provisioning.

        No network requests are made and no server-side session is revoked.
        Returns whether a saved session was removed. Active clients must close
        first: logout uses the same exclusive lock as authentication and playback.
        """
        # The worker owns the lifetime lock until the atomic update completes,
        # including when the awaiting caller is cancelled.
        return await asyncio.to_thread(logout_account, state_path, store_library())

    async def get_playback(self, track_id: str) -> dict[str, Any]:
        """Request signed Store playback for a catalog song.

        Requires :meth:`AppleMusicApi.from_apple_auth`. Returns the raw Store
        document after checking for refusals and a matching ``songId``.
        Does not start a lease or fetch playlists, licenses, or media bytes.
        """
        if self._store is None:
            raise GamdlAuthenticationError(
                "Direct Store playback requires Apple Account authentication."
            )
        return await self._store.get_playback(track_id)

    async def start_playback_lease(self) -> dict[str, Any]:
        """Explicitly request a Store playback lease and validate its duration.

        Returns the raw reply. Leases expire server-side and are not renewed
        automatically; ordinary track dispatch does not require this call.
        """
        if self._store is None:
            raise GamdlAuthenticationError(
                "Store playback leases require Apple Account authentication."
            )
        return await self._store.start_playback_lease()

    async def get_fairplay_key(self, track_id: str, key_uri: str) -> ContentKey:
        """Acquire a FairPlay content key using the current Apple Account login.

        The key is returned only in memory. No separate device, Wrapper login,
        or playback lease is created. Unsupported license formats raise an error.
        """
        if self._store is None:
            raise GamdlAuthenticationError(
                "FairPlay licensing requires Apple Account authentication."
            )
        return await self._store.get_fairplay_key(track_id, key_uri)
