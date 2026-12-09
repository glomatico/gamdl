"""The SDK retains cookie/redirect ownership across the HTTPX worker adapter."""

import unittest
from unittest.mock import patch

import httpx

from gamdl._vendor.apple_auth import HttpRequest
from gamdl.api.apple_music.app import transport as store_transport
from gamdl.api.exceptions import AppleStoreError, GamdlTransportError


class StoreTransportTests(unittest.TestCase):
    def transport(self, handler):
        client = httpx.Client(transport=httpx.MockTransport(handler))
        with patch.object(
            store_transport.httpx, "Client", return_value=client
        ) as factory:
            transport = store_transport.StoreTransport()
        context = factory.call_args.kwargs["verify"]
        self.assertTrue(context.check_hostname)
        self.assertTrue(context.verify_mode)
        self.addCleanup(transport.close)
        return transport

    def test_preserves_duplicate_headers_and_sdk_controls_cookies_and_redirects(self):
        seen = []

        def handler(request):
            seen.append(request)
            return httpx.Response(
                302,
                headers=[
                    ("set-cookie", "one=1; Path=/"),
                    ("set-cookie", "two=2; Path=/"),
                    ("location", "https://elsewhere.invalid/"),
                ],
                content=b"response",
            )

        transport = self.transport(handler)
        for _ in range(2):
            reply = transport(
                HttpRequest(
                    "https://store.apple.com/endpoint",
                    "POST",
                    {"cookie": "sdk=owned", "X-Token": "fixture"},
                    b"request",
                )
            )
            self.assertEqual(reply.status, 302)
            self.assertEqual(reply.body, b"response")
            self.assertEqual(len([h for h in reply.headers if h[0] == "set-cookie"]), 2)
        self.assertEqual(len(seen), 2)
        for request in seen:
            self.assertEqual(request.headers["cookie"], "sdk=owned")
            self.assertEqual(request.content, b"request")
        self.assertFalse(transport._client.cookies)

    def test_network_failure_is_redacted_and_response_size_is_bounded(self):
        def failure(_request):
            raise httpx.ConnectError("private signed URL")

        transport = self.transport(failure)
        request = HttpRequest("https://store.apple.com/endpoint", "GET", {}, b"")
        with self.assertRaises(GamdlTransportError) as caught:
            transport(request)
        self.assertNotIn("private", str(caught.exception))
        transport = self.transport(lambda _: httpx.Response(200, content=b"12345"))
        with patch.object(store_transport, "_MAX_RESPONSE", 4):
            with self.assertRaisesRegex(AppleStoreError, "size limit"):
                transport(request)
        with self.assertRaisesRegex(AppleStoreError, "HTTPS"):
            transport(HttpRequest("http://store.apple.com/", "GET", {}, b""))
