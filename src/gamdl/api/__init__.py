"""Asynchronous Apple Music and iTunes clients."""

from gamdl.transport import ApiHttpClient, RequestPacer

from .apple_music import AppleMusicApi
from .exceptions import (
    AppleStoreError,
    GamdlApiError,
    GamdlApiResponseError,
    GamdlAuthenticationError,
    GamdlRateLimitError,
    GamdlTransportError,
)
from .itunes import ItunesApi

__all__ = [
    "ApiHttpClient",
    "AppleMusicApi",
    "AppleStoreError",
    "GamdlApiError",
    "GamdlApiResponseError",
    "GamdlAuthenticationError",
    "GamdlRateLimitError",
    "GamdlTransportError",
    "ItunesApi",
    "RequestPacer",
]
