"""Browser authentication, web playback and license exchange."""

from .drm import DrmEndpoints
from .playback import PlaybackEndpoints


class WebEndpoints(PlaybackEndpoints, DrmEndpoints):
    """Browser endpoint groups using the facade's HTTP client and credentials."""


__all__ = ["WebEndpoints"]
