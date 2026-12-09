"""Playback proofs retain the SDK's device binding and redact malformed inputs."""

import base64
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, call, patch

from gamdl import _native
from gamdl.api.apple_music.app import playback as store_playback
from gamdl.api.exceptions import AppleStoreError


class StorePlaybackTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory(prefix="gamdl-playback-test-")
        self.addCleanup(scratch.cleanup)
        self.state = Path(scratch.name)
        (self.state / "store").mkdir()
        self.identity = {
            "version": 1,
            "guid": "AABBCCDDEEFF",
            "hardware_hash": "12" * 20,
        }
        self.write_identity()
        self.account_id = "12345"
        self.headers = {"X-Apple-AMD-M": base64.b64encode(b"P" * 60).decode()}

        self.generate_packet = MagicMock(return_value=b"S" * 708)
        tools = patch.object(_native, "store_playback_proof", self.generate_packet)
        tools.start()
        self.addCleanup(tools.stop)

    def write_identity(self):
        (self.state / "store" / "identity.json").write_text(json.dumps(self.identity))

    def load(self):
        return store_playback.StorePlayback.from_device(
            self.state, "AABBCCDDEEFF", self.account_id, self.headers
        )

    def test_reopen_keeps_identity_and_generates_fresh_account_bound_packets(self):
        path = self.state / "store" / "identity.json"
        original = path.read_bytes()
        first, reopened = self.load(), self.load()
        self.assertEqual(first.guid, reopened.guid)
        self.assertNotEqual(first.guid, self.identity["guid"])
        self.assertEqual(len(first.guid), 111)
        for sync_type in (302, 308, 302):
            self.assertEqual(base64.b64decode(reopened.packet(sync_type)), b"S" * 708)
        self.assertEqual(
            self.generate_packet.call_args_list,
            [
                call(
                    12345,
                    bytes.fromhex(first.guid.split(".")[0]),
                    b"P" * 60,
                    sync_type,
                )
                for sync_type in (302, 308, 302)
            ],
        )
        self.assertEqual(original, path.read_bytes())
        self.assertNotIn(first.guid, repr(first))
        self.assertNotIn("12345", repr(first))

    def test_identity_is_device_bound_not_account_bound(self):
        first = self.load()
        self.account_id = "67890"
        self.assertEqual(first.guid, self.load().guid)
        self.identity["hardware_hash"] = "34" * 20
        self.write_identity()
        self.assertNotEqual(first.guid, self.load().guid)

    def test_mismatched_login_and_invalid_headers_are_rejected(self):
        self.identity["guid"] = "001122334455"
        self.write_identity()
        with self.assertRaisesRegex(AppleStoreError, "does not match"):
            self.load()
        self.identity["guid"] = "AABBCCDDEEFF"
        self.write_identity()
        for header in ("private-bad-base64", base64.b64encode(b"private").decode()):
            with self.subTest(header=header):
                self.headers["X-Apple-AMD-M"] = header
                with self.assertRaises(AppleStoreError) as caught:
                    self.load()
                self.assertNotIn("private", str(caught.exception))
        self.generate_packet.assert_not_called()

    def test_bad_native_packets_and_exceptions_are_redacted(self):
        playback = self.load()
        for packet in (None, b"S" * 707, "private-native-error"):
            self.generate_packet.return_value = packet
            with self.assertRaisesRegex(AppleStoreError, "playback packet"):
                playback.packet(302)
        self.generate_packet.side_effect = RuntimeError("private profile detail")
        with self.assertRaises(AppleStoreError) as caught:
            playback.packet(302)
        self.assertNotIn("private", str(caught.exception))
