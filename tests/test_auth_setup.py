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
        state = self.path.parent / "account.json"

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
            result = self.invoke("auth", "--apple-auth-path", str(state))
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(
            [call.kwargs["password"] for call in prompt.await_args_list],
            [False, True, True],
        )
        self.assertEqual(load_config(self.path).auth.apple_auth_path, str(state))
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
            result = self.invoke("auth", "--apple-auth-path", "new-account.json")
        self.assertEqual(result.exit_code, 1)
        self.assertNotIn("private failure", result.output)
        self.assertEqual(self.path.read_bytes(), before)

    def test_no_config_auth_is_rejected(self):
        result = self.runner.invoke(main, ["--no-config", "auth"])
        self.assertEqual(result.exit_code, 1)
        self.assertIn("requires YAML configuration", result.output)

    def test_logout_never_authenticates_or_prompts_and_can_ignore_yaml(self):
        with (
            patch("gamdl.cli.commands.auth.authenticate") as authenticate,
            patch("gamdl.cli.commands.auth.save_auth_options") as save,
            patch(
                "gamdl.cli.commands.auth.AppleMusicApi.logout_apple_auth",
                return_value=True,
            ) as logout,
        ):
            result = self.runner.invoke(
                main,
                [
                    "--no-config",
                    "auth",
                    "--logout",
                    "--apple-auth-path",
                    "account.json",
                ],
            )
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertIn("Local Apple Account session removed", result.output)
        logout.assert_awaited_once_with("account.json")
        authenticate.assert_not_called()
        save.assert_not_called()

    def test_logout_and_sign_in_again_are_mutually_exclusive(self):
        with patch("gamdl.cli.commands.auth.AppleMusicApi.logout_apple_auth") as logout:
            result = self.invoke("auth", "--logout", "--sign-in-again")
        self.assertEqual(result.exit_code, 2, result.output)
        self.assertIn("mutually exclusive", result.output)
        logout.assert_not_called()

    def test_directory_config_migrates_to_file_and_explicit_file_wins(self):
        old = self.path.parent / "old-device"
        for extra, expected in (
            ("", str(old) + ".json"),
            ("  apple_auth_path: chosen.json\n", "chosen.json"),
        ):
            with self.subTest(extra=extra):
                self.path.write_text(f"auth:\n  apple_auth_state_dir: {old}\n" + extra)
                self.assertEqual(load_config(self.path).auth.apple_auth_path, expected)
                self.assertNotIn("apple_auth_state_dir", self.path.read_text())
