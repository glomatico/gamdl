"""HTTP adapter for the bundled SDK's synchronous worker-thread callback."""

from __future__ import annotations

from pathlib import Path

import httpx

from gamdl._vendor import apple_auth

from ...exceptions import AppleStoreError, GamdlTransportError

_MAX_RESPONSE = 16 * 1024 * 1024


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
                return apple_auth.HttpResponse(
                    response.status_code,
                    bytes(body),
                    tuple(response.headers.multi_items()),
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
