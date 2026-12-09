"""Browser cookie import and public web-player developer-token discovery."""

from __future__ import annotations

import re
from http.cookiejar import MozillaCookieJar
from urllib.parse import urljoin

from gamdl.transport import ApiHttpClient

from ...constants import APPLE_MUSIC_URL
from ...exceptions import GamdlApiResponseError, GamdlAuthenticationError

_JS_URI = re.compile(r'/((?:assets/)?index[~-][^/"\s]+\.js)')
_TOKEN = re.compile(r'"(eyJ[A-Za-z0-9_\-]+\.eyJ[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+)"')


def media_user_token_from_cookies(path: str) -> str:
    """Read a music-user token from an exported Netscape-format cookies file.

    The file must contain a ``media-user-token`` cookie for
    ``music.apple.com``. Cookie expiry is not validated at load time;
    authentication is checked when the API requests account metadata.

    Raises:
        GamdlAuthenticationError: Cookie file cannot be loaded or the token
            cannot be found.
    """
    jar = MozillaCookieJar(path)
    try:
        jar.load(ignore_discard=True, ignore_expires=True)
    except (OSError, ValueError) as exc:
        raise GamdlAuthenticationError("Could not load Apple Music cookies") from exc

    for cookie in jar:
        if (
            cookie.name == "media-user-token"
            and cookie.domain.lstrip(".").lower() == "music.apple.com"
            and cookie.value
        ):
            return cookie.value
    raise GamdlAuthenticationError("Apple Music media-user-token cookie is missing")


async def fetch_developer_token(http: ApiHttpClient) -> str:
    """Discover an Apple Music web-player developer token (best-effort).

    Fetches the public homepage, locates the bundled player JavaScript, and
    extracts a JWT-shaped token. This depends on Apple's current web-player
    layout and may require updates when their frontend changes.

    Args:
        http: Shared HTTP client used for both discovery requests.

    Returns:
        Discovered developer-token string; no session is saved to disk.

    Raises:
        GamdlApiResponseError: Script URL or token cannot be located.
    """
    homepage = await http.get_text(
        APPLE_MUSIC_URL,
        operation="discover_developer_token_home",
        follow_redirects=True,
    )
    match = _JS_URI.search(homepage)
    if not match:
        raise GamdlApiResponseError("Apple Music web-player script was not found")

    script_url = urljoin(APPLE_MUSIC_URL + "/", match.group(1))
    script = await http.get_text(
        script_url, operation="discover_developer_token_script"
    )
    match = _TOKEN.search(script)
    if not match:
        raise GamdlApiResponseError("Apple Music developer token was not found")
    return match.group(1)
