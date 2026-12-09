"""Public web-player developer-token discovery."""

from __future__ import annotations

import re
from urllib.parse import urljoin

from gamdl.transport import ApiHttpClient

from ...constants import APPLE_MUSIC_URL
from ...exceptions import GamdlApiResponseError

_JS_URI = re.compile(r'/((?:assets/)?index[~-][^/"\s]+\.js)')
_TOKEN = re.compile(r'"(eyJ[A-Za-z0-9_\-]+\.eyJ[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+)"')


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
