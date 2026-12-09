"""The live check exercises the public API and keeps diagnostics credential-free."""

import io
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from tests import live_apple_auth as probe


def api():
    handle = MagicMock()
    handle.__aenter__.return_value = handle
    handle.start_playback_lease = AsyncMock()
    return handle


class StoreProbeTests(unittest.IsolatedAsyncioTestCase):
    async def test_reopen_has_no_login_callbacks_and_lease_precedes_dispatch(self):
        first, reopened = api(), api()
        events = []
        reopened.start_playback_lease.side_effect = lambda: events.append("lease")
        state = Path("device")
        with (
            patch.object(
                probe.AppleMusicApi, "from_apple_auth", side_effect=[first, reopened]
            ) as factory,
            patch.object(
                probe,
                "check_store_playback",
                side_effect=lambda *_: events.append("track"),
            ),
            patch.object(probe, "check_store_stream") as stream,
            patch.object(probe, "check_amp") as amp,
            redirect_stdout(io.StringIO()),
        ):
            await probe.probe(state, "123", with_lease=True)
        self.assertEqual(events, ["lease", "track"])
        self.assertEqual(factory.await_args_list[0].args, (state,))
        self.assertEqual(
            set(factory.await_args_list[0].kwargs), {"get_credentials", "get_2fa_code"}
        )
        self.assertEqual(factory.await_args_list[1].args, (state,))
        self.assertEqual(factory.await_args_list[1].kwargs, {})
        first.__aexit__.assert_awaited_once()
        reopened.__aexit__.assert_awaited_once()
        stream.assert_awaited_once_with(reopened, "123")
        amp.assert_awaited_once_with(reopened, "123")

    async def test_dispatch_failure_is_redacted_and_does_not_hide_amp_checks(self):
        first, reopened = api(), api()
        with (
            patch.object(
                probe.AppleMusicApi, "from_apple_auth", side_effect=[first, reopened]
            ),
            patch.object(
                probe,
                "check_store_playback",
                side_effect=RuntimeError("private signed URL"),
            ),
            patch.object(probe, "check_amp") as amp,
            redirect_stdout(io.StringIO()),
            self.assertRaises(probe.ProbeError) as caught,
        ):
            await probe.probe(Path("device"), "123")
        self.assertNotIn("private", str(caught.exception))
        amp.assert_awaited_once_with(reopened, "123")
        reopened.start_playback_lease.assert_not_awaited()
        reopened.__aexit__.assert_awaited_once()

    async def test_master_must_match_track_and_be_readable(self):
        handle = api()
        handle.get_playback = AsyncMock()
        url = "https://cdn.example.invalid/P42_signed.m3u8?token=private"
        with patch.object(probe.StreamTransport, "get_manifest") as manifest:
            for song in ({"songId": 456}, {}):
                handle.get_playback.return_value = {
                    "songList": [{**song, "mp-hls-playlist-url": url}]
                }
                with self.assertRaises(probe.ProbeError):
                    await probe.check_store_playback(handle, "123")
            manifest.assert_not_awaited()
            handle.get_playback.return_value = {
                "songList": [{"songId": 123, "mp-hls-playlist-url": url}]
            }
            manifest.return_value = SimpleNamespace(playlists=[])
            with self.assertRaisesRegex(probe.ProbeError, "HLS master"):
                await probe.check_store_playback(handle, "123")
            manifest.return_value = SimpleNamespace(playlists=[object()])
            await probe.check_store_playback(handle, "123")
            manifest.assert_awaited_with(url)
