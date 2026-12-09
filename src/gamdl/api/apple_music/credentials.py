"""In-memory token credentials shared by AMP and browser endpoints."""

from dataclasses import dataclass

from ..constants import APPLE_MUSIC_URL


@dataclass(frozen=True, repr=False)
class AppleMusicCredentials:
    """Hold Apple Music credentials in memory without exposing them in repr.

    These fields are not persisted or automatically refreshed. Avoid logging
    the attributes individually, even at debug level.
    """

    developer_token: str
    media_user_token: str | None = None

    def __repr__(self) -> str:
        return "AppleMusicCredentials(<redacted>)"

    @property
    def headers(self) -> dict[str, str]:
        """Build token headers for an authenticated AMP or browser request."""
        headers = {
            "authorization": f"Bearer {self.developer_token}",
            "origin": APPLE_MUSIC_URL,
        }
        if self.media_user_token:
            headers["cookie"] = f"media-user-token={self.media_user_token}"
        return headers
