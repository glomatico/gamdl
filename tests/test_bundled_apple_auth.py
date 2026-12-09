"""Wheel smoke tests for the embedded SDK, using synthetic identities only."""

import os
import plistlib
import unittest
from unittest.mock import Mock, patch

from gamdl import _native
from gamdl._vendor.apple_auth import Device, Library, StoreSession, __version__


class BundledAuthTests(unittest.TestCase):
    def test_embedded_sdk_needs_no_external_library_and_restores_device_state(self):
        with patch.dict(os.environ, {"APPLE_AUTH_LIBRARY": "/does/not/exist"}):
            library = Library()
        self.assertEqual(str(library.path), _native.__file__)
        self.assertEqual(library.version, __version__)
        self.assertTrue(library.features["store_protocols"])
        no_http = Mock(side_effect=AssertionError("Local state must not contact Apple"))
        with Device.memory(
            platform="android", library=library, transport=no_http
        ) as first:
            snapshot = first.serialize_state()
        with Device.memory(
            initial_state=snapshot, library=library, transport=no_http
        ) as reopened:
            self.assertEqual(reopened.info.platform, "android")
            self.assertEqual(reopened.serialize_state(), snapshot)
        no_http.assert_not_called()

    def test_native_plist_and_store_session_abi_round_trip(self):
        document = {
            "version": 1,
            "kind": "apple-auth-store",
            "protocol": "android-music",
            "account": {"dsPersonId": "12345", "passwordToken": "synthetic"},
            "storefront": "143441-1,29",
            "guid": "AABBCCDDEEFF",
            "cookies": [],
        }
        for fmt in (plistlib.FMT_XML, plistlib.FMT_BINARY):
            with self.subTest(fmt=fmt):
                with StoreSession.from_plist(
                    plistlib.dumps(document, fmt=fmt)
                ) as session:
                    self.assertEqual(plistlib.loads(session.plist()), document)
                    self.assertEqual(session.account_id, "12345")
                    self.assertEqual(session.protocol, "android_music")
                    headers = session.headers("https://play.itunes.apple.com/")
                    self.assertEqual(headers["X-Dsid"], "12345")

    def test_worker_transport_callback_surfaces_python_exception(self):
        class CallbackError(Exception):
            pass

        transport = Mock(side_effect=CallbackError)
        with Device.memory(platform="android", transport=transport) as device:
            with self.assertRaises(CallbackError):
                device.provision_store()
        self.assertTrue(transport.called)

    def test_native_playback_proofs_are_fresh_and_validate_inputs(self):
        for sync_type in (302, 308):
            first = _native.store_playback_proof(12345, b"M" * 18, b"P" * 60, sync_type)
            second = _native.store_playback_proof(
                12345, b"M" * 18, b"P" * 60, sync_type
            )
            self.assertEqual(len(first), 708)
            self.assertEqual(first[:4], bytes.fromhex("04020001"))
            self.assertNotEqual(first[4:16], second[4:16])
            self.assertNotEqual(first[16:], second[16:])
        for dsid, machine, profile, kind in (
            (0, b"M" * 18, b"P" * 60, 302),
            (12345, b"M" * 17, b"P" * 60, 302),
            (12345, b"M" * 18, b"P" * 59, 302),
            (12345, b"M" * 18, b"P" * 60, 303),
        ):
            with self.assertRaises(ValueError):
                _native.store_playback_proof(dsid, machine, profile, kind)
