"""Shared AMP request handling and pagination for the public Apple Music API."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import urljoin, urlsplit

from ...constants import APPLE_MUSIC_API_URL
from ...exceptions import GamdlApiResponseError
from .account import AccountEndpoints
from .assets import AssetsEndpoints
from .catalog import CatalogEndpoints
from .library import LibraryEndpoints
from .search import SearchEndpoints


class AmpEndpoints(
    AccountEndpoints,
    AssetsEndpoints,
    CatalogEndpoints,
    LibraryEndpoints,
    SearchEndpoints,
):
    """AMP endpoint groups using the facade's HTTP client and token credentials."""

    @staticmethod
    def _amp_url(path: str) -> str:
        """Only send Apple Music credentials to the AMP host."""
        url = urljoin(APPLE_MUSIC_API_URL + "/", path)
        parsed = urlsplit(url)
        if parsed.scheme != "https" or parsed.netloc != "amp-api.music.apple.com":
            raise GamdlApiResponseError("Invalid Apple Music API pagination URL")
        return url

    async def _get(
        self,
        path: str,
        *,
        operation: str,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Fetch one AMP API response and reject top-level API errors."""
        result = await self.http.request_json(
            "GET",
            self._amp_url(path),
            operation=operation,
            params=params,
            headers=self.credentials.headers,
        )
        if result.get("errors"):
            raise GamdlApiResponseError(
                f"Apple Music API reported errors during {operation}",
                service="apple_music",
            )
        return result

    async def _iterate_pages(
        self,
        page: dict[str, Any],
        *,
        result_type: str | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        """Iterate ``data``/``next`` pages, or one nested search result group.

        For grouped searches, every fetched page must contain
        ``results[result_type]``. Repeated pagination cursors and invalid
        collection shapes raise :class:`GamdlApiResponseError` rather than
        silently skipping results or looping indefinitely.
        """
        seen: set[str] = set()
        while True:
            collection = page
            if result_type is not None:
                results = page.get("results")
                if not isinstance(results, dict):
                    raise GamdlApiResponseError(
                        "Apple Music search pagination response has no results object"
                    )
                collection = results.get(result_type)
                if not isinstance(collection, dict):
                    raise GamdlApiResponseError(
                        "Apple Music search pagination response has no requested type"
                    )

            data = collection.get("data")
            if not isinstance(data, list):
                raise GamdlApiResponseError(
                    "Apple Music API pagination response has no data list"
                )
            for item in data:
                yield item
            next_url = collection.get("next")
            if next_url is None:
                return
            if not isinstance(next_url, str) or not next_url or next_url in seen:
                raise GamdlApiResponseError("Invalid Apple Music API pagination cursor")
            seen.add(next_url)
            page = await self.get_extended_api_data(next_url)

    async def get_extended_api_data(self, next_uri: str) -> dict[str, Any]:
        """Fetch a server-provided pagination link from the AMP API.

        Only HTTPS links targeting ``amp-api.music.apple.com`` are allowed;
        this prevents forwarding authentication headers to another host.
        ``next_uri`` may be a relative URI or an absolute AMP URL.
        """
        return await self._get(next_uri, operation="get_extended_api_data")
