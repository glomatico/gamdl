"""Lyrics-only exports must work independently of audio playback and DRM."""

from __future__ import annotations

import tempfile
import unittest
from io import StringIO
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from click.testing import CliRunner
from rich.console import Console

from gamdl.api.exceptions import GamdlApiResponseError
from gamdl.cli.commands.runner import run_rip
from gamdl.cli.main import main
from gamdl.cli.options import RipOptions
from gamdl.download import Downloader, FileStatus, PathFormatter
from gamdl.media import MediaSource, MusicVideo, Playlist, Song

TTML = (
    '<tt xmlns="http://www.w3.org/ns/ttml"><body><div>'
    '<p begin="1s" end="2s"><span begin="1s" end="1.5s">Hello </span>'
    '<span begin="1.5s" end="2s">world</span></p></div></body></tt>'
)


class LyricsOnlyTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.api = Mock(active_subscription=True, storefront="us")
        self.api.get_lyrics = AsyncMock(
            return_value={"data": [{"attributes": {"ttml": TTML}}]}
        )
        self.api.get_syllable_lyrics = AsyncMock(
            return_value={"data": [{"attributes": {"ttml": TTML}}]}
        )
        self.api.get_album = AsyncMock(
            return_value={
                "data": [
                    {
                        "attributes": {
                            "name": "Album",
                            "artistName": "Album Artist",
                            "trackCount": 2,
                        },
                        "relationships": {
                            "tracks": {
                                "data": [
                                    {"attributes": {"discNumber": 1}},
                                    {"attributes": {"discNumber": 2}},
                                ]
                            }
                        },
                    }
                ]
            }
        )
        self.song = Song.from_metadata(
            {
                "id": "123",
                "type": "songs",
                # Deliberately no playParams: playback need not be available.
                "attributes": {
                    "name": "Song",
                    "artistName": "Track Artist",
                    "albumName": "Album",
                    "discNumber": 1,
                    "trackNumber": 1,
                    "hasLyrics": True,
                },
                "relationships": {"albums": {"data": [{"id": "456"}]}},
            },
            api=self.api,
        )
        self.downloader = Downloader(path_formatter=PathFormatter(self.root))
        self.downloader._prepare_file = AsyncMock(
            side_effect=AssertionError("Audio preparation must not run")
        )

    async def test_catalog_paths_original_ttml_and_no_audio_requests(self):
        result = await self.downloader.download_lyrics(
            self.song, lyrics_file_format="enhanced-ttml"
        )
        self.assertEqual(result.status, FileStatus.CREATED)
        self.assertEqual(result.path, self.root / "Album Artist/Album/1-01 Song.ttml")
        self.assertEqual(result.path.read_text(), TTML)
        self.assertEqual(
            [path for path in self.root.rglob("*") if path.is_file()],
            [result.path],
        )
        self.api.get_syllable_lyrics.assert_awaited_once()
        self.api.get_lyrics.assert_not_awaited()
        self.downloader._prepare_file.assert_not_awaited()
        self.api.get_webplayback.assert_not_called()
        self.api.get_playback.assert_not_called()
        self.api.get_assets.assert_not_called()

    async def test_existing_file_skip_overwrite_and_ttml_format_refresh(self):
        output = self.root / "song.lrc"
        output.write_text("existing lyrics")
        result = await self.downloader.download_lyrics(self.song, output)
        self.assertEqual(result.status, FileStatus.SKIPPED)
        self.api.get_lyrics.assert_not_awaited()
        self.assertEqual(output.read_text(), "existing lyrics")
        result = await self.downloader.download_lyrics(
            self.song, output, overwrite=True
        )
        self.assertEqual(result.status, FileStatus.OVERWRITTEN)
        self.assertEqual(output.read_text(), "[00:01.00]Hello world")

        output = self.root / "song.ttml"
        output.write_text("<tt><body/></tt>")
        result = await self.downloader.download_lyrics(
            self.song, output, lyrics_file_format="enhanced-ttml"
        )
        self.assertEqual(result.status, FileStatus.OVERWRITTEN)
        self.assertEqual(output.read_text(), TTML)

    async def test_unavailable_and_unsynced_formats_create_no_files(self):
        self.api.get_lyrics.side_effect = GamdlApiResponseError(
            "Not found", status_code=404
        )
        result = await self.downloader.download_lyrics(
            self.song, self.root / "missing.lrc"
        )
        self.assertEqual(result.status, FileStatus.UNAVAILABLE)
        self.api.get_lyrics.side_effect = None
        self.song.invalidate()
        self.api.get_song = AsyncMock(
            return_value={
                "data": [
                    {"id": "123", "type": "songs", "attributes": {"hasLyrics": True}}
                ]
            }
        )
        self.api.get_lyrics.return_value = {
            "data": [
                {
                    "attributes": {
                        "ttml": "<tt><body><div><p>Plain</p></div></body></tt>"
                    }
                }
            ]
        }
        result = await self.downloader.download_lyrics(
            self.song, self.root / "unsynced.lrc"
        )
        self.assertEqual(result.status, FileStatus.UNAVAILABLE)
        self.assertEqual(list(self.root.iterdir()), [])
        result = await self.downloader.download_lyrics(
            self.song, self.root / "plain.txt", lyrics_file_format="text"
        )
        self.assertEqual(result.path.read_text(), "Plain")

    async def test_library_upload_is_unavailable_without_playback(self):
        song = Song.from_metadata(
            {
                "id": "i.upload",
                "type": "library-songs",
                "relationships": {"catalog": {"data": []}},
            },
            api=self.api,
        )
        result = await self.downloader.download_lyrics(song)
        self.assertEqual(result.status, FileStatus.UNAVAILABLE)
        self.assertEqual(list(self.root.iterdir()), [])
        self.api.get_webplayback.assert_not_called()
        self.api.get_lyrics.assert_not_awaited()

    async def test_library_catalog_mapping_and_paginated_album_disc_count(self):
        record = await self.song.get_metadata()
        self.api.get_song = AsyncMock(return_value={"data": [record]})
        relationship = self.api.get_album.return_value["data"][0]["relationships"][
            "tracks"
        ]
        relationship["data"] = [{"attributes": {"discNumber": 1}}]
        relationship["next"] = "/v1/catalog/us/albums/456/tracks?offset=1"

        async def tracks(album_id):
            yield {"attributes": {"discNumber": 1}}
            yield {"attributes": {"discNumber": 2}}

        self.api.iter_album_tracks = tracks
        song = Song.from_metadata(
            {
                "id": "i.mapped",
                "type": "library-songs",
                "attributes": {"hasLyrics": True},
                "relationships": {"catalog": {"data": [{"id": "123"}]}},
            },
            api=self.api,
        )
        result = await self.downloader.download_lyrics(song)
        self.assertEqual(result.path, self.root / "Album Artist/Album/1-01 Song.lrc")
        self.api.get_lyrics.assert_awaited_once_with("123", language=None)
        self.api.get_webplayback.assert_not_called()

    async def test_collection_track_fetches_missing_album_relationship(self):
        full = await self.song.get_metadata()
        self.api.get_song = AsyncMock(return_value={"data": [full]})
        song = Song.from_metadata(
            {key: value for key, value in full.items() if key != "relationships"},
            api=self.api,
        )
        result = await self.downloader.download_lyrics(song)
        self.assertEqual(result.path, self.root / "Album Artist/Album/1-01 Song.lrc")
        self.api.get_song.assert_awaited_once_with("123", include="albums,artists")
        self.api.get_playback.assert_not_called()

    async def test_api_failure_propagates_without_claiming_media_was_saved(self):
        error = GamdlApiResponseError("Forbidden", status_code=403)
        self.api.get_lyrics.side_effect = error
        with self.assertRaises(GamdlApiResponseError) as caught:
            await self.downloader.download_lyrics(self.song, self.root / "song.lrc")
        self.assertIs(caught.exception, error)
        self.assertEqual(list(self.root.iterdir()), [])

    async def test_output_extension_validation_cannot_overwrite_audio(self):
        output = self.root / "song.m4a"
        output.write_bytes(b"existing audio")
        with self.assertRaisesRegex(ValueError, "Lyrics output must end in .lrc"):
            await self.downloader.download_lyrics(self.song, output, overwrite=True)
        self.assertEqual(output.read_bytes(), b"existing audio")
        self.api.get_lyrics.assert_not_awaited()

    async def test_playlist_templates_and_album_lookup_reuse(self):
        self.api.get_playlist = AsyncMock(
            return_value={
                "data": [
                    {
                        "id": "pl.test",
                        "attributes": {"name": "Favorites", "curatorName": "DJ"},
                    }
                ]
            }
        )
        playlist = Playlist("pl.test", api=self.api)
        self.song.source = MediaSource("playlist_tracks", "pl.test", 2, playlist)
        self.downloader.path_formatter = PathFormatter(
            self.root,
            album_folder_template="{playlist_artist}/{playlist_title}",
            multi_disc_file_template="{playlist_track:02d} {title}",
        )
        first = await self.downloader.download_lyrics(self.song)
        self.assertEqual(first.path, self.root / "DJ/Favorites/03 Song.lrc")
        second = Song.from_metadata(await self.song.get_metadata(), api=self.api)
        await self.downloader.download_lyrics(second)
        self.api.get_album.assert_awaited_once_with("456")

    async def test_runner_bypasses_drm_database_artwork_and_media_download(self):
        song = self.song
        video = MusicVideo.from_metadata(
            {"id": "789", "type": "music-videos", "attributes": {"name": "Video"}},
            api=self.api,
        )

        class Resolver:
            def __init__(self, *args, **kwargs):
                pass

            async def from_url(self, url):
                yield song
                yield video

        buffer = StringIO()
        options = RipOptions(
            urls=("https://music.apple.com/us/song/test/123",),
            output_dir=str(self.root),
            lyrics_only=True,
            lyrics_file_format="enhanced-ttml",
            no_lyrics_file=True,
            save_cover=True,
            save_playlist=True,
            use_album_date=True,
            database_path=str(self.root / "index.sqlite3"),
            ask_song_codec=True,
        )
        with (
            patch(
                "gamdl.cli.commands.runner._authenticate",
                AsyncMock(return_value=self.api),
            ),
            patch("gamdl.cli.commands.runner.MediaResolver", Resolver),
            patch(
                "gamdl.cli.commands.runner.output_console",
                return_value=Console(file=buffer),
            ),
            patch("gamdl.cli.commands.runner.create_drm", AsyncMock()) as drm,
            patch("gamdl.cli.commands.runner.MediaDatabase") as database,
            patch("gamdl.cli.commands.runner.ItunesApi.create", AsyncMock()) as itunes,
            patch.object(Downloader, "download", AsyncMock()) as audio,
        ):
            self.assertEqual(await run_rip(options), 0)
        drm.assert_not_awaited()
        database.assert_not_called()
        itunes.assert_not_awaited()
        audio.assert_not_awaited()
        self.assertIn(
            "1 downloaded, 0 overwritten, 1 skipped, 0 failed", buffer.getvalue()
        )
        files = [path for path in self.root.rglob("*") if path.is_file()]
        self.assertEqual(files, [self.root / "Album Artist/Album/1-01 Song.ttml"])


class LyricsOnlyCliTests(unittest.TestCase):
    def test_flag_and_legacy_alias_reach_rip_library_and_search(self):
        received = []

        async def run(options):
            received.append(options)
            return 0

        with (
            patch("gamdl.cli.commands.runner.run_rip", side_effect=run),
            patch("gamdl.cli.commands.library.require_terminal"),
            patch("gamdl.cli.commands.search.require_terminal"),
        ):
            for command in (
                ["rip", "https://music.apple.com/us/song/test/123"],
                ["library"],
                ["search", "test"],
            ):
                for flag in ("--lyrics-only", "--synced-lyrics-only"):
                    with self.subTest(command=command, flag=flag):
                        result = CliRunner().invoke(
                            main,
                            [
                                "--no-config",
                                *command,
                                flag,
                                "--lyrics-file-format",
                                "enhanced-ttml",
                            ],
                        )
                        self.assertEqual(result.exit_code, 0, result.output)
                        self.assertTrue(received[-1].lyrics_only)
                        self.assertEqual(
                            received[-1].lyrics_file_format, "enhanced-ttml"
                        )
