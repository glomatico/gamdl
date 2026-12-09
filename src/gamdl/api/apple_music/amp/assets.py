"""AMP streaming assets shared by browser and Apple Account clients."""

from __future__ import annotations

from typing import Any


class AssetsEndpoints:
    """Streaming metadata; media fetching and license exchange live elsewhere."""

    async def get_assets(
        self,
        media_id: str,
        *,
        kind: str = "song",
        include_license_urls: bool = True,
        hls_encryption: str = "CBC",
        hls_profile: str = "enhancedHls",
    ) -> dict[str, Any]:
        """Retrieve streaming asset metadata for a song or other media item.

        ``kind`` uses Apple's asset API identifiers: ``"song"`` for songs
        and ``"musicVideo"`` for music videos (not ``"music-video"``).
        ``hls_encryption`` and ``hls_profile`` select the requested HLS
        configuration. The response is raw Apple metadata; downloading and
        decrypting media are responsibilities of higher-level components.
        """
        params: dict[str, Any] = {
            "id": media_id,
            "kind": kind,
            "includeLicenseUrls": include_license_urls,
            "hlsEncryption": hls_encryption,
        }
        if hls_profile:
            params["hlsProfile"] = hls_profile
        return await self._get("/v1/play/assets", operation="get_assets", params=params)
