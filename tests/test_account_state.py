"""Native snapshot migration, atomic updates, locking and local logout."""

import base64
import json
import os
import plistlib
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from filelock import FileLock

from gamdl._vendor.apple_auth import Device, StoreSession
from gamdl.api import AppleMusicApi, AppleStoreError
from gamdl.api.apple_music.app.client import store_library
from gamdl.api.apple_music.app.state import AccountState, account_path, logout_account


class AccountStateTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.path = self.root / "account.json"
        self.library = store_library()
        self.no_http = Mock(
            side_effect=AssertionError("Local operations must not contact Apple")
        )
        with StoreSession.from_plist(
            plistlib.dumps(
                {
                    "version": 1,
                    "kind": "apple-auth-store",
                    "protocol": "android-music",
                    "account": {
                        "dsPersonId": "12345",
                        "passwordToken": "synthetic-secret",
                    },
                    "storefront": "143441-1,29",
                    "guid": "AABBCCDDEEFF",
                    "cookies": [
                        {
                            "name": "session",
                            "value": "synthetic-cookie",
                            "domain": "apple.com",
                            "path": "/",
                            "expires": 0,
                            "host_only": False,
                        }
                    ],
                }
            ),
            library=self.library,
        ) as session:
            self.session = session.serialize()
        with self.library.client(
            device_platform="android", transport=self.no_http
        ) as client:
            client.set_session_data(b"synthetic-account-secret")
            client.set_session_data(self.session, kind="store")
            self.snapshot = client.serialize_state()

    def directory(self):
        directory = self.root / "account"
        directory.mkdir()
        for name, data in json.loads(self.snapshot)["files"].items():
            (directory / name).write_bytes(base64.b64decode(data))
        # SDK snapshots also carry opaque Store provisioning. Its actual
        # cryptographic validity is exercised by the live restored-device probe.
        (directory / "store").mkdir()
        (directory / "store/identity.json").write_bytes(
            b'{"synthetic":"store identity"}'
        )
        (directory / "store/adi.pb").write_bytes(b"synthetic-store-provisioning")
        (directory / "notes.txt").write_text("unrelated user data")
        return directory

    def test_snapshot_reopens_in_sdk_and_logout_retains_device_identity(self):
        self.path.write_bytes(self.snapshot)
        with Device.memory(
            initial_state=self.snapshot, transport=self.no_http, library=self.library
        ) as device:
            self.assertEqual(device.store_session.account_id, "12345")
            self.assertIn(
                "synthetic-cookie",
                device.store_session.headers("https://play.itunes.apple.com/")[
                    "Cookie"
                ],
            )
        self.assertTrue(logout_account(self.path, self.library))
        cleared = self.path.read_bytes()
        before, after = json.loads(self.snapshot)["files"], json.loads(cleared)["files"]
        self.assertEqual(before["identity.json"], after["identity.json"])
        for name in ("account-session.plist", "store-account-session.plist"):
            self.assertFalse(base64.b64decode(after[name]))
        with Device.memory(
            initial_state=cleared, transport=self.no_http, library=self.library
        ) as device:
            self.assertIsNone(device.session)
            self.assertIsNone(device.store_session)
        self.assertFalse(logout_account(self.path, self.library))
        self.no_http.assert_not_called()

    def test_directory_migration_moves_known_records_and_preserves_unrelated_files(
        self,
    ):
        directory = self.directory()
        before = {
            name.relative_to(directory).as_posix(): name.read_bytes()
            for name in directory.rglob("*")
            if name.is_file()
        }
        with AccountState(directory).locked() as state:
            data = state.load(self.library)
            with Device.memory(
                initial_state=data, transport=self.no_http, library=self.library
            ) as device:
                self.assertEqual(device.store_session.account_id, "12345")
                state.save(device.serialize_state())
        saved = json.loads(self.path.read_bytes())["files"]
        for name, value in before.items():
            if name == "notes.txt":
                self.assertEqual((directory / name).read_bytes(), value)
                self.assertNotIn(name, saved)
            else:
                self.assertEqual(base64.b64decode(saved[name]), value)
                self.assertFalse((directory / name).exists())
        self.assertTrue(logout_account(directory, self.library))
        after = json.loads(self.path.read_bytes())["files"]
        for name in ("identity.json", "store/identity.json", "store/adi.pb"):
            self.assertEqual(saved[name], after[name])
        # Neither the old path nor the new path can resurrect the removed login.
        self.assertFalse(logout_account(directory, self.library))
        self.assertFalse(logout_account(self.path, self.library))
        self.assertEqual(account_path(directory), self.path)

    def test_default_path_imports_the_previous_default_directory(self):
        with patch("pathlib.Path.home", return_value=self.root):
            legacy = self.root / ".gamdl" / "apple-auth"
            legacy.mkdir(parents=True)
            with self.library.client(legacy, device_platform="android") as client:
                client.set_session_data(self.session, kind="store")
            self.assertTrue(logout_account(None, self.library))
            self.assertTrue((self.root / ".gamdl/apple-auth.json").is_file())
            self.assertFalse((legacy / "store-account-session.plist").exists())

    def test_failed_atomic_replace_preserves_previous_file_and_cleans_temporary_data(
        self,
    ):
        self.path.write_bytes(self.snapshot)
        with AccountState(self.path).locked() as state:
            with patch(
                "gamdl.api.apple_music.app.state.os.replace",
                side_effect=OSError("private detail"),
            ):
                with self.assertRaisesRegex(AppleStoreError, "Could not save") as error:
                    state.save(b"new-state")
            self.assertNotIn("private", str(error.exception))
        self.assertEqual(self.path.read_bytes(), self.snapshot)
        self.assertFalse(list(self.root.glob(".account.json.*")))

    def test_failed_migration_never_removes_source_records(self):
        directory = self.directory()
        before = {p: p.read_bytes() for p in directory.rglob("*") if p.is_file()}
        with AccountState(directory).locked() as state:
            data = state.load(self.library)
            with patch(
                "gamdl.api.apple_music.app.state.os.replace", side_effect=OSError
            ):
                with self.assertRaises(AppleStoreError):
                    state.save(data)
        self.assertFalse(self.path.exists())
        for path, data in before.items():
            self.assertEqual(path.read_bytes(), data)

    def test_lock_covers_atomic_replaces_and_other_processes(self):
        with AccountState(self.path).locked() as state:
            state.save(self.snapshot)
            state.save(self.snapshot)
            command = (
                "import sys; from filelock import FileLock, Timeout\n"
                "try:\n"
                " with FileLock(sys.argv[1], timeout=0): sys.exit(1)\n"
                "except Timeout: pass\n"
            )
            subprocess.run(
                [sys.executable, "-c", command, str(self.path) + ".lock"], check=True
            )
            with self.assertRaisesRegex(AppleStoreError, "Another process"):
                logout_account(self.path, self.library)
        self.assertTrue(logout_account(self.path, self.library))

    def test_migration_respects_legacy_client_lock(self):
        directory = self.directory()
        with FileLock(directory / ".gamdl-probe.lock", timeout=0):
            with self.assertRaisesRegex(AppleStoreError, "Another process"):
                with AccountState(directory).locked():
                    self.fail("Acquired a device in use by an older client")
        self.assertFalse(self.path.exists())

    def test_corrupt_snapshot_is_never_replaced_or_restored_from_old_login(self):
        directory = self.directory()
        before = (directory / "store-account-session.plist").read_bytes()
        for data in (
            b"",
            b"private-invalid-json",
            b'{"kind":"apple-auth-state","version":99}',
        ):
            with self.subTest(data=data):
                self.path.write_bytes(data)
                with self.assertRaises(AppleStoreError) as error:
                    logout_account(directory, self.library)
                self.assertNotIn("private", str(error.exception))
                self.assertEqual(self.path.read_bytes(), data)
                self.assertEqual(
                    (directory / "store-account-session.plist").read_bytes(), before
                )

    def test_missing_account_is_idempotent_without_creating_a_device(self):
        self.assertFalse(logout_account(self.path, self.library))
        self.assertFalse(self.path.exists())
        self.no_http.assert_not_called()

    @unittest.skipIf(os.name == "nt", "POSIX permission bits")
    def test_snapshot_and_lock_are_private(self):
        with AccountState(self.path).locked() as state:
            state.save(self.snapshot)
            self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(
                Path(str(self.path) + ".lock").stat().st_mode & 0o777, 0o600
            )


class LogoutApiTests(unittest.IsolatedAsyncioTestCase):
    async def test_logged_out_account_requires_sign_in_without_using_network(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "account.json"
            with Device.memory(platform="android", library=store_library()) as device:
                path.write_bytes(device.serialize_state())
            self.assertFalse(await AppleMusicApi.logout_apple_auth(path))
            with patch("gamdl.api.apple_music.client.fetch_developer_token") as fetch:
                with self.assertRaisesRegex(AppleStoreError, "sign-in is required"):
                    await AppleMusicApi.from_apple_auth(path)
            fetch.assert_not_called()
            with Device.memory(
                initial_state=path.read_bytes(), library=store_library()
            ) as device:
                self.assertIsNone(device.store_session)
