"""Startup warnings are informative, do not disclose account details or block rip."""

from __future__ import annotations

import unittest
from io import StringIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from rich.console import Console

from gamdl.cli.commands.rip import RipOptions
from gamdl.cli.commands.runner import run_rip
from gamdl.cli.warnings import (
    warn_content_restrictions,
)
from gamdl.drm import Drm


class CliWarningsTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.lines = StringIO()
        self.console = Console(file=self.lines, force_terminal=False)

    def test_account_content_restrictions(self):
        for restrictions, warned in (
            (None, False),
            ({}, False),
            ({"music": "explicit"}, True),
            ({"music": "clean", "musicVideos": "clean"}, True),
            ({"unexpected": True}, True),
            ("unrecognized", False),
        ):
            with self.subTest(restrictions=restrictions):
                self.lines.seek(0)
                self.lines.truncate()
                api = SimpleNamespace(account_restrictions=restrictions)
                warn_content_restrictions(api, self.console)
                self.assertEqual(
                    "Your Apple Music account has content restrictions enabled"
                    in self.lines.getvalue(),
                    warned,
                )
                self.assertNotIn("explicit", self.lines.getvalue())

    async def test_high_resolution_warning_reports_only_insufficient_drm(self):
        cases = (
            ("widevine", 3, 2160, True, "Widevine L3"),
            ("widevine", 2, 1440, True, "Widevine L2"),
            ("widevine", 1, 2160, False, None),
            ("widevine", 3, 1080, False, None),
            ("widevine", 3, 720, False, None),
            ("widevine", None, 2160, False, None),
            ("playready", 2000, 2160, True, "PlayReady SL2000"),
            ("playready", 150, 1440, True, "PlayReady SL150"),
            ("playready", 3000, 2160, False, None),
            ("playready", None, 2160, False, None),
        )
        from gamdl.cli.warnings import warn_high_resolution_security

        for backend, level, max_height, warned, description in cases:
            with self.subTest(backend=backend, level=level, height=max_height):
                self.lines.seek(0)
                self.lines.truncate()
                cdm = Mock(security_level=level)
                drm = (
                    Drm.from_widevine(Mock(), cdm=cdm)
                    if backend == "widevine"
                    else Drm.from_playready(Mock(), cdm=cdm)
                )
                await warn_high_resolution_security(
                    drm, self.console, max_height=max_height
                )
                message = " ".join(self.lines.getvalue().split())
                self.assertEqual("above 1080p" in message, warned)
                if warned:
                    self.assertIn(description, message)
                    self.assertIn(f"{max_height}p", message)
                    self.assertIn("Widevine L1 or PlayReady SL3000", message)
                else:
                    self.assertEqual(message, "")

    async def test_high_resolution_warning_ignores_unknown_test_drm(self):
        from gamdl.cli.warnings import warn_high_resolution_security

        await warn_high_resolution_security(Mock(), self.console, max_height=2160)
        self.assertEqual(self.lines.getvalue(), "")

    async def test_rip_warns_when_high_height_and_low_drm(self):
        from gamdl.cli.warnings import warn_high_resolution_security

        options = RipOptions(
            urls=("https://music.apple.com/br/song/example/1",),
            output_dir="Test Music",
            max_height=2160,
            no_tracebacks=True,
        )
        api = SimpleNamespace(active_subscription=True, account_restrictions=None)
        drm = Drm.from_widevine(Mock(), cdm=Mock(security_level=3))
        original_warning = warn_high_resolution_security

        async def record_warning(device, output, *, max_height):
            self.assertIs(device, drm)
            await original_warning(device, output, max_height=max_height)

        with (
            patch(
                "gamdl.cli.commands.runner.output_console", return_value=self.console
            ),
            patch(
                "gamdl.cli.commands.runner._authenticate",
                new_callable=AsyncMock,
                return_value=api,
            ),
            patch(
                "gamdl.cli.commands.runner.create_drm",
                new_callable=AsyncMock,
                return_value=drm,
            ),
            patch(
                "gamdl.cli.commands.runner.warn_high_resolution_security",
                side_effect=record_warning,
            ),
            patch(
                "gamdl.cli.commands.runner.Downloader",
                side_effect=RuntimeError("stop after warning"),
            ),
        ):
            self.assertEqual(await run_rip(options), 1)
        self.assertIn("Widevine L3", self.lines.getvalue())
