"""Public Apple Music facade coordinating AMP, browser and native App APIs."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx

from gamdl.transport import ApiHttpClient, RequestPacer
from gamdl.drm.models import ContentKey

from ..auth import (
    CredentialsPrompt,
    TwoFactorPrompt,
    credentials_from_wrapper,
)
from ..exceptions import GamdlAuthenticationError
from ..wrapper import WrapperApi
from .amp import AmpEndpoints
from .amp.account import get_account_info
from .app import AppleMusicStore
from .credentials import AppleMusicCredentials
from .web import WebEndpoints
from .web.auth import fetch_developer_token, media_user_token_from_cookies


class AppleMusicApi(AmpEndpoints, WebEndpoints):
    """Access Apple Music catalog, library, search, and playback endpoints.

    Endpoint methods return the unmodified JSON response as a dictionary.
    ``iter_*`` methods instead yield individual resource dictionaries, fetching
    additional pages on demand. API calls are not made until an iterator is
    consumed.

    Create instances with ``from_apple_auth()``, ``create()``, ``from_cookies()``, or
    ``from_wrapper()``. Use them as asynchronous context managers to release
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
    async def create(
        cls,
        *,
        storefront: str | None = None,
        language: str = "en-US",
        token: str | None = None,
        media_user_token: str | None = None,
        client: httpx.AsyncClient | None = None,
        pacer: RequestPacer | None = None,
    ) -> AppleMusicApi:
        """Create a client from tokens, optionally discovering missing credentials.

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
        state_dir: str | Path | None = None,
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

        Defaults to ``~/.gamdl/apple-auth``. With no callbacks this only uses a
        saved login. A fresh login or an expired Store credential can request
        email/password; Apple decides whether to invoke the verification callback.
        ``sign_in_again`` explicitly requests a fresh login on the same device.
        The SDK persists the Store account. The exchanged AMP credentials stay
        in memory and are validated with the account endpoint on every open.
        The device remains exclusively locked until :meth:`aclose`; playback
        requests reuse that native session and never prompt for another login.
        """
        state = (
            Path(state_dir).expanduser()
            if state_dir is not None
            else Path.home() / ".gamdl" / "apple-auth"
        ).resolve()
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
            api = await cls.create(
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

    @classmethod
    async def from_cookies(
        cls,
        path: str,
        **kwargs: Any,
    ) -> AppleMusicApi:
        """Create an authenticated client using a Netscape cookies file.

        The file must contain ``media-user-token`` for ``music.apple.com``.
        Additional keyword arguments are forwarded to :meth:`create`.
        Cookies are read from disk but never migrated or persisted by this API.
        """
        return await cls.create(
            media_user_token=media_user_token_from_cookies(path),
            **kwargs,
        )

    @classmethod
    async def from_wrapper(
        cls,
        wrapper: WrapperApi,
        **kwargs: Any,
    ) -> AppleMusicApi:
        """Create a client using authentication tokens from an active wrapper.

        Wrapper must expose both the developer and music-user tokens through
        its trusted local ``/session/credentials`` endpoint.
        Additional keyword arguments are forwarded to :meth:`create`.
        """
        credentials = credentials_from_wrapper(await wrapper.get_credentials())
        return await cls.create(
            token=credentials.developer_token,
            media_user_token=credentials.media_user_token,
            **kwargs,
        )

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
