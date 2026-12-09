"""Configuration-selected fallback never probes or switches to another CDM."""

import builtins
import tempfile
import unittest
from io import StringIO
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

import yaml
from rich.console import Console

from gamdl.cli.config.loader import load_config
from gamdl.cli.errors import short_error
from gamdl.cli.warnings import warn_alac_without_kotone
from gamdl.drm import DRMInfo, Drm, DrmBackend, DrmConfigurationError


class FallbackTests(unittest.IsolatedAsyncioTestCase):
    def test_selection_is_based_on_configuration_not_available_libraries(self):
        info = DRMInfo(
            fairplay_streaming="skd://fixture", encryption_method="SAMPLE-AES"
        )
        for fallback, wvd, prd, expected in (
            ("auto", None, None, DrmBackend.WIDEVINE),
            ("auto", "custom.wvd", None, DrmBackend.WIDEVINE),
            ("auto", "custom.wvd", "custom.prd", DrmBackend.PLAYREADY),
            ("widevine", "custom.wvd", "custom.prd", DrmBackend.WIDEVINE),
            ("playready", "custom.wvd", "custom.prd", DrmBackend.PLAYREADY),
        ):
            for disabled in (False, True):
                with self.subTest(fallback=fallback, prd=prd, disabled=disabled):
                    drm = Drm.from_account(
                        Mock(),
                        drm_fallback=fallback,
                        disable_kotone=disabled,
                        widevine_device_path=wvd,
                        playready_device_path=prd,
                    )
                    self.assertEqual(drm.backend, expected)
                    self.assertIsNone(drm._cdm)
                    self.assertIs(drm.for_stream(info, song_hls=False), drm)
                    selected = drm.for_stream(info, song_hls=True)
                    self.assertEqual(
                        selected.backend, expected if disabled else DrmBackend.FAIRPLAY
                    )
                    path = prd if expected == DrmBackend.PLAYREADY else wvd
                    self.assertEqual(drm._device_path, Path(path) if path else None)

    async def test_missing_selected_library_is_actionable_and_never_switches(self):
        original_import = builtins.__import__
        for backend in ("playready", "widevine"):
            imports = []

            def importing(name, *args, **kwargs):
                if name.startswith(("pywidevine", "pyplayready")):
                    imports.append(name)
                    if name.startswith("py" + backend):
                        raise ModuleNotFoundError("synthetic missing dependency")
                    self.fail("Must not import the other backend")
                return original_import(name, *args, **kwargs)

            provider = Mock(get_fairplay_key=AsyncMock())
            drm = Drm.from_account(
                provider,
                disable_kotone=True,
                playready_device_path="test.prd" if backend == "playready" else None,
            )
            with patch("builtins.__import__", side_effect=importing):
                with self.assertRaises(DrmConfigurationError) as caught:
                    await drm._get_cdm()
            message, expected = short_error(caught.exception)
            self.assertTrue(expected)
            self.assertIn(f"gamdl[{backend}]", message)
            self.assertTrue(imports)
            self.assertEqual(drm.backend.value, backend)
            provider.get_fairplay_key.assert_not_awaited()

    def test_legacy_migration_preserves_explicit_selection_and_new_fields_win(self):
        for legacy in ("auto", "fairplay", "widevine", "playready"):
            with tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / "config.yml"
                path.write_text(
                    yaml.safe_dump(
                        {
                            "auth": {
                                "drm_backend": legacy,
                                "device_path": "old.device",
                                "widevine_device_path": "new.wvd",
                            }
                        }
                    )
                )
                auth = load_config(path).auth
                self.assertEqual(auth.widevine_device_path, "new.wvd")
                self.assertEqual(
                    auth.disable_kotone, legacy in {"widevine", "playready"}
                )
                self.assertEqual(
                    auth.drm_fallback,
                    legacy if legacy in {"widevine", "playready"} else "auto",
                )
                if legacy == "playready":
                    self.assertEqual(auth.playready_device_path, "old.device")
                saved = yaml.safe_load(path.read_text())["auth"]
                self.assertNotIn("device_path", saved)
                self.assertNotIn("drm_backend", saved)

    def test_alac_warning_requires_both_kotone_disabled_and_alac_selected(self):
        for disabled, codecs, expected in (
            (False, ["alac"], False),
            (True, ["aac-web"], False),
            (True, ["alac-hires"], True),
            (True, ["aac", "alac"], True),
            (True, [], False),
        ):
            output = StringIO()
            warned = warn_alac_without_kotone(
                Console(file=output, width=120), disable_kotone=disabled, codecs=codecs
            )
            self.assertEqual(warned, expected)
            self.assertEqual("ALAC may be unavailable" in output.getvalue(), expected)
