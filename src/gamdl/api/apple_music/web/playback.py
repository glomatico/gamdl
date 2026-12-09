"""Browser playback metadata for catalog and personal-library tracks."""

from __future__ import annotations

from typing import Any

from ...constants import APPLE_MUSIC_WEBPLAYBACK_URL
from ...exceptions import GamdlApiResponseError


class PlaybackEndpoints:
    """Streaming metadata endpoints; does not fetch DRM licenses or media bytes."""

    async def get_webplayback(
        self, track_id: str, *, is_library: bool = False
    ) -> dict[str, Any]:
        """Request playback metadata for a catalog or library track.

        ``is_library`` sends ``universalLibraryId`` instead of the catalog
        ``salableAdamId``. The endpoint may reject unavailable media with a
        ``dialog`` response, which is converted to an API error.
        """
        body = {
            ("universalLibraryId" if is_library else "salableAdamId"): track_id,
            "language": self.language,
        }
        response = await self.http.request_json(
            "POST",
            APPLE_MUSIC_WEBPLAYBACK_URL,
            operation="get_webplayback",
            json=body,
            headers=self.credentials.headers,
        )
        if response.get("dialog"):
            raise GamdlApiResponseError("Apple Music web playback was rejected")
        return response
