"""HTTP adapter for the bundled SDK's synchronous worker-thread callback."""

from __future__ import annotations

from pathlib import Path
import plistlib
from xml.parsers.expat import ExpatError

import httpx

from gamdl._vendor import apple_auth

from ...exceptions import AppleStoreError, GamdlTransportError

_MAX_RESPONSE = 16 * 1024 * 1024


def _store_login_response(
    url: httpx.URL, method: str, status: int, body: bytes
) -> bytes:
    """Adapt action-less native login success to apple-auth v0.1.3's schema.

    Some accounts receive status=0 and session credentials without the legacy
    SetUserAndReset action. Never infer success from a token alone or rewrite
    explicit failures/challenges. Keep this compatibility shim outside the
    pristine bundled SDK.
    """
    if (
        method != "POST"
        or status != 200
        or url.host != "auth.itunes.apple.com"
        or url.path.rstrip("/") not in {"/auth/v1/native", "/auth/v1/native/fast"}
    ):
        return body
    try:
        reply = plistlib.loads(body)
    except (ValueError, plistlib.InvalidFileException, ExpatError):
        return body
    if (
        not isinstance(reply, dict)
        or "action" in reply
        or type(reply.get("status")) is not int
        or reply["status"] != 0
        or reply.get("m-allowed") is not True
        or not isinstance(reply.get("passwordToken"), str)
        or not reply["passwordToken"]
        or not str(reply.get("dsPersonId", "")).isdigit()
        or any(
            reply.get(key) not in (None, "", 0, "0")
            for key in ("failureType", "errorCode")
        )
    ):
        return body
    reply["action"] = {"kind": "SetUserAndReset"}
    return plistlib.dumps(reply)


class StoreTransport:
    """Supply HTTPS only; the SDK owns request signing, redirects and cookies."""

    def __init__(self) -> None:
        context = httpx.create_ssl_context()
        context.load_verify_locations(
            cafile=str(Path(apple_auth.__file__).with_name("apple-roots.pem"))
        )
        self._client = httpx.Client(
            verify=context,
            timeout=httpx.Timeout(90, connect=15),
            follow_redirects=False,
        )

    def __call__(self, request: apple_auth.HttpRequest) -> apple_auth.HttpResponse:
        try:
            url = httpx.URL(request.url)
            if url.scheme != "https":
                raise AppleStoreError("Store transport requires HTTPS.")
            # Construct directly, bypassing HTTPX's cookie/header merging.
            outgoing = httpx.Request(
                request.method, url, headers=request.headers, content=request.body
            )
            response = self._client.send(outgoing, stream=True)
            try:
                body = bytearray()
                for chunk in response.iter_bytes():
                    if len(body) + len(chunk) > _MAX_RESPONSE:
                        raise AppleStoreError("Store response exceeds the size limit.")
                    body.extend(chunk)
                original = bytes(body)
                normalized = _store_login_response(
                    url, request.method, response.status_code, original
                )
                headers = tuple(response.headers.multi_items())
                if normalized != original:
                    headers = tuple(
                        (key, value)
                        for key, value in headers
                        if key.lower() not in {"content-length", "content-encoding"}
                    )
                return apple_auth.HttpResponse(
                    response.status_code,
                    normalized,
                    headers,
                )
            finally:
                response.close()
        except httpx.HTTPError:
            raise GamdlTransportError(
                "Could not connect to the Apple Store.", service="apple_store"
            ) from None
        finally:
            self._client.cookies.clear()

    def close(self) -> None:
        self._client.close()
