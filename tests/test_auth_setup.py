"""Apple Account prompts, lifecycle and configuration migration."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import yaml
from click.testing import CliRunner

from gamdl.api import GamdlAuthenticationError
from gamdl.cli.config.loader import load_config
from gamdl.cli.main import main


class _FakeClient:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        pass


class AuthSetupTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "config.yml"
        self.runner = CliRunner()

    def invoke(self, *args):
        return self.runner.invoke(main, ["--config", str(self.path), *args])

    def test_legacy_config_migrates_without_discarding_download_settings(self):
        original = (
            "auth:\n  mode: wrapper\n  wrapper_url: http://localhost\n"
            "  cookies_path: old.txt\n  media_user_token: old-secret\n"
            "  device_path: old.wvd\n  drm_backend: playready\n"
            "download:\n  segment_concurrency: 3\n"
        )
        self.path.write_text(original)
        settings = load_config(self.path)
        self.assertEqual(settings.download.segment_concurrency, 3)
        self.assertEqual(settings.auth.playready_device_path, "old.wvd")
        self.assertEqual(settings.auth.drm_fallback, "playready")
        self.assertTrue(settings.auth.disable_kotone)
        saved = yaml.safe_load(self.path.read_text())
        for key in ("mode", "wrapper_url", "cookies_path", "media_user_token"):
            self.assertNotIn(key, saved["auth"])
        self.assertEqual(self.path.with_suffix(".yml.bak").read_text(), original)
        self.assertEqual(
            self.path.with_suffix(".yml.bak").stat().st_mode & 0o777, 0o600
        )
        self.assertNotIn("old-secret", self.invoke("config", "show").output)

    def test_sign_in_prompts_only_when_sdk_requests_them(self):
        state = self.path.parent / "device"

        async def create(state_dir, *, get_credentials, get_2fa_code, **kwargs):
            self.assertEqual(state_dir, str(state))
            self.assertEqual(await get_credentials(), ("email", "password"))
            self.assertEqual(await get_2fa_code(), "123456")
            return _FakeClient()

        with (
            patch(
                "gamdl.cli.session.ask_text",
                new_callable=AsyncMock,
                side_effect=["email", "password", "123456"],
            ) as prompt,
            patch(
                "gamdl.cli.session.AppleMusicApi.from_apple_auth", side_effect=create
            ),
        ):
            result = self.invoke("auth", "--apple-auth-state-dir", str(state))
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(
            [call.kwargs["password"] for call in prompt.await_args_list],
            [False, True, True],
        )
        self.assertEqual(load_config(self.path).auth.apple_auth_state_dir, str(state))
        for secret in ("email", "password", "123456"):
            self.assertNotIn(secret, self.path.read_text())
            self.assertNotIn(secret, result.output)

    def test_saved_login_and_sign_in_again(self):
        with (
            patch("gamdl.cli.session.ask_text") as prompt,
            patch(
                "gamdl.cli.session.AppleMusicApi.from_apple_auth",
                new_callable=AsyncMock,
                return_value=_FakeClient(),
            ) as create,
        ):
            result = self.invoke("auth")
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertFalse(create.await_args.kwargs["sign_in_again"])
            result = self.invoke("auth", "--sign-in-again")
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertTrue(create.await_args.kwargs["sign_in_again"])
        prompt.assert_not_called()

    def test_failed_validation_does_not_save_new_device_or_expose_error(self):
        self.path.write_text("auth:\n  apple_auth_state_dir: old-device\n")
        load_config(self.path)
        before = self.path.read_bytes()
        with patch(
            "gamdl.cli.session.AppleMusicApi.from_apple_auth",
            side_effect=GamdlAuthenticationError("private failure"),
        ):
            result = self.invoke("auth", "--apple-auth-state-dir", "new-device")
        self.assertEqual(result.exit_code, 1)
        self.assertNotIn("private failure", result.output)
        self.assertEqual(self.path.read_bytes(), before)

    def test_no_config_auth_is_rejected(self):
        result = self.runner.invoke(main, ["--no-config", "auth"])
        self.assertEqual(result.exit_code, 1)
        self.assertIn("requires YAML configuration", result.output)
