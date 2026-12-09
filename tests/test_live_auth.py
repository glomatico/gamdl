"""Live tests use only the requested SDK device and never prompt."""

import unittest
from unittest.mock import AsyncMock, patch

from gamdl.api import GamdlAuthenticationError
from tests.live_auth import LiveSettings, open_live_session


class LiveAuthTests(unittest.IsolatedAsyncioTestCase):
    async def test_saved_session_owns_lifecycle(self):
        api = AsyncMock()
        api.__aenter__.return_value = api
        with patch(
            "tests.live_auth.AppleMusicApi.from_apple_auth", return_value=api
        ) as create:
            async with open_live_session(
                LiveSettings(apple_auth_state_dir="device")
            ) as session:
                self.assertIs(session.api, api)
                self.assertEqual(session.source, "apple-auth")
            self.assertEqual(create.await_args.args, ("device",))
            self.assertNotIn("get_credentials", create.await_args.kwargs)
        api.__aexit__.assert_awaited_once()

    async def test_failed_login_is_not_replaced_by_another_account(self):
        with patch(
            "tests.live_auth.AppleMusicApi.from_apple_auth",
            side_effect=GamdlAuthenticationError("rejected"),
        ):
            with self.assertRaises(GamdlAuthenticationError):
                async with open_live_session(LiveSettings()):
                    self.fail("Unexpected authenticated session")
