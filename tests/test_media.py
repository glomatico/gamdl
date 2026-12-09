"""Offline contracts for the lazy media layer and source resolution."""

import asyncio
import unittest
from unittest.mock import AsyncMock, Mock

from gamdl.api.exceptions import (
    GamdlApiResponseError,
    GamdlAuthenticationError,
    GamdlRateLimitError,
)
from gamdl.media import (
    DEFAULT_AUTO_SELECT,
    Cover,
    CoverFormat,
    GamdlMediaError,
    Lyrics,
    LyricsFormat,
    LyricsFormatUnavailableError,
    LyricsLine,
    Media,
    MediaResolver,
    MusicVideo,
    SelectionKind,
    SelectionRequiredError,
    Song,
    UnsupportedMediaError,
    UploadedVideo,
)

SONG_DATA = {
    "id": "1559885421",
    "type": "songs",
    "attributes": {
        "name": "Never Gonna Give You Up",
        "artistName": "Rick Astley",
        "albumName": "Whenever You Need Somebody",
        "trackNumber": 1,
        "playParams": {"id": "1559885421", "kind": "song"},
        "artwork": {"url": "https://example.test/{w}x{h}.{f}", "width": 2000},
    },
}
VIDEO_DATA = {
    "id": "299199411",
    "type": "music-videos",
    "attributes": {
        "name": "Never Gonna Give You Up",
        "playParams": {"id": "299199411", "kind": "musicVideo"},
    },
}
PLAYBACK_TAG_DATA = {
    "kind": "song",
    "itemId": "1559885421",
    "itemName": "Never Gonna Give You Up",
    "artistName": "Rick Astley",
    "artistId": "669771",
    "playlistName": "Whenever You Need Somebody",
    "playlistId": "1559885420",
    "playlistArtistName": "Rick Astley",
    "sort-name": "Never Gonna Give You Up",
    "sort-artist": "Rick Astley",
    "trackNumber": 1,
    "trackCount": 10,
    "discNumber": 1,
    "discCount": 1,
    "genre": "Pop",
    "genreId": 14,
    "composerName": "Mike Stock, Matt Aitken & Pete Waterman",
    "releaseDate": "1987-07-27T07:00:00Z",
    "explicit": 0,
    "s": 143503,
    "xid": "BMGRightsManagementUKLtd:isrc:GBARL9300135",
}
TTML = (
    '<tt xmlns="http://www.w3.org/ns/ttml" xml:lang="en">'
    '<body><div><p begin="00:00:01.200" end="00:00:02.500">'
    '<span begin="1.2s" end="1.7s">Hello </span>'
    '<span begin="1.7s" end="2.5s">world</span></p>'
    '<p begin="3.000s" end="4.000s">Another line</p></div>'
    "<div><p>Untimed line</p></div></body></tt>"
)


def fake_api():
    api = Mock(supports_store_playback=False)
    api.get_song = AsyncMock(return_value={"data": [SONG_DATA]})
    api.get_library_song = AsyncMock(return_value={"data": [SONG_DATA]})
    api.get_lyrics = AsyncMock(return_value={"data": [{"attributes": {"ttml": TTML}}]})
    api.get_syllable_lyrics = AsyncMock(
        return_value={"data": [{"attributes": {"ttml": TTML}}]}
    )
    api.get_assets = AsyncMock(return_value={"results": {"assets": [{"url": "test"}]}})
    api.get_webplayback = AsyncMock(
        return_value={
            "songList": [
                {"songId": "1559885421", "assets": [{"metadata": PLAYBACK_TAG_DATA}]}
            ]
        }
    )
    api.get_music_video = AsyncMock(return_value={"data": [VIDEO_DATA]})
    api.get_uploaded_video = AsyncMock(
        return_value={"data": [{"id": "2", "type": "uploaded-videos"}]}
    )
    return api


class MediaFactoryTests(unittest.IsolatedAsyncioTestCase):
    async def test_lazy_from_id_and_prefetched_from_metadata(self):
        api = fake_api()
        song = Song.from_id(SONG_DATA["id"], api=api)
        self.assertEqual(song.type, "songs")
        api.get_song.assert_not_awaited()
        self.assertEqual(await song.get_metadata(), SONG_DATA)
        self.assertEqual(await song.get_metadata(), SONG_DATA)
        api.get_song.assert_awaited_once_with(SONG_DATA["id"])

        seeded = Media.from_metadata(SONG_DATA, api=api)
        self.assertIsInstance(seeded, Song)
        self.assertEqual(await seeded.get_metadata(), SONG_DATA)
        api.get_song.assert_awaited_once()
        self.assertIsInstance(Media.from_metadata(VIDEO_DATA, api=api), MusicVideo)
        self.assertIsInstance(
            Media.from_id("2", api=api, media_type="uploaded-videos"), UploadedVideo
        )
        self.assertFalse(issubclass(UploadedVideo, MusicVideo))

    async def test_library_factories_and_wrong_types(self):
        api = fake_api()
        media = Media.from_metadata(
            {"type": "library-songs", "id": "i.123", "attributes": {}}, api=api
        )
        self.assertIsInstance(media, Song)
        self.assertTrue(media.is_library)
        self.assertEqual(media.type, "library-songs")
        with self.assertRaises(UnsupportedMediaError):
            Media.from_id("123", api=api)
        with self.assertRaises(UnsupportedMediaError):
            Song.from_metadata(VIDEO_DATA, api=api)
        with self.assertRaises(UnsupportedMediaError):
            Media.from_metadata({"id": "11", "type": "albums"}, api=api)
        with self.assertRaises(UnsupportedMediaError):
            UploadedVideo.from_id("22", api=api, is_library=True)

    async def test_video_specific_metadata_endpoints(self):
        api = fake_api()
        video = MusicVideo.from_id("299199411", api=api)
        uploaded = UploadedVideo.from_id("2", api=api)
        self.assertEqual((await video.get_metadata())["type"], "music-videos")
        self.assertEqual((await uploaded.get_metadata())["type"], "uploaded-videos")
        api.get_music_video.assert_awaited_once_with("299199411")
        api.get_uploaded_video.assert_awaited_once_with("2")

    async def test_concurrent_fetch_is_shared_and_cancel_safe(self):
        started = asyncio.Event()
        allow = asyncio.Event()

        async def fetch(_media_id):
            started.set()
            await allow.wait()
            return {"data": [SONG_DATA]}

        api = fake_api()
        api.get_song.side_effect = fetch
        song = Song.from_id(SONG_DATA["id"], api=api)
        first = asyncio.create_task(song.get_metadata())
        await started.wait()
        second = asyncio.create_task(song.get_metadata())
        await asyncio.sleep(0)
        first.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await first
        allow.set()
        self.assertEqual(await second, SONG_DATA)
        self.assertEqual(await song.get_metadata(), SONG_DATA)
        api.get_song.assert_awaited_once()

    async def test_failure_retry_and_invalidation(self):
        api = fake_api()
        api.get_song.side_effect = [RuntimeError("temporary"), {"data": [SONG_DATA]}]
        song = Song.from_id(SONG_DATA["id"], api=api)
        with self.assertRaises(RuntimeError):
            await song.get_metadata()
        self.assertEqual(await song.get_metadata(), SONG_DATA)
        self.assertEqual(api.get_song.await_count, 2)
        song.invalidate()
        api.get_song.side_effect = None
        self.assertEqual(await song.get_metadata(), SONG_DATA)
        self.assertEqual(api.get_song.await_count, 3)


class SongOperationTests(unittest.IsolatedAsyncioTestCase):
    async def test_cover_only_uses_catalog_metadata(self):
        api = fake_api()
        song = Song.from_id(SONG_DATA["id"], api=api)
        cover = await song.get_cover()
        self.assertIsInstance(cover, Cover)
        self.assertEqual(cover.get_raw_url(), "https://example.test/{w}x{h}.{f}")
        self.assertEqual(
            cover.get_formatted_url(width=1000, height=1000, format="png"),
            "https://example.test/1000x1000.png",
        )
        api.get_song.assert_awaited_once()
        api.get_webplayback.assert_not_awaited()

    async def test_cover_format_validation_and_missing_artwork(self):
        cover = Cover.from_metadata(SONG_DATA["attributes"]["artwork"])
        self.assertEqual({value.value for value in CoverFormat}, {"jpg", "png"})
        with self.assertRaises(ValueError):
            cover.get_formatted_url(width=0, height=200)
        with self.assertRaises(ValueError):
            cover.get_formatted_url(width=100, height=100, format="gif")
        with self.assertRaises(ValueError):
            cover.get_formatted_url(width=100, height=100, format="raw")
        no_cover = Song.from_metadata(
            {"id": "1", "type": "songs", "attributes": {}}, api=fake_api()
        )
        self.assertIsNone(await no_cover.get_cover())

    async def test_cover_format_supports_legacy_apple_fixed_jpg_template(self):
        cover = Cover.from_metadata(
            {
                "url": "https://is1-ssl.mzstatic.com/image/thumb/example/"
                "{w}x{h}bb.jpg?version=1"
            }
        )
        self.assertEqual(
            cover.get_formatted_url(width=1200, height=1200),
            "https://is1-ssl.mzstatic.com/image/thumb/example/"
            "1200x1200bb.jpg?version=1",
        )
        self.assertEqual(
            cover.get_formatted_url(width=1200, height=1200, format="png"),
            "https://is1-ssl.mzstatic.com/image/thumb/example/"
            "1200x1200bb.png?version=1",
        )
        self.assertEqual(
            cover.get_formatted_url(width=1200, height=1200, format=CoverFormat.PNG),
            "https://is1-ssl.mzstatic.com/image/thumb/example/"
            "1200x1200bb.png?version=1",
        )
        cover_ac = Cover.from_metadata({"url": "https://example.test/{w}x{h}ac.jpg"})
        self.assertEqual(
            cover_ac.get_formatted_url(width=640, height=640, format="png"),
            "https://example.test/640x640ac.png",
        )

    async def test_cover_maximum_resolution_replaces_entire_size_component(self):
        for template in (
            "{w}x{h}.{f}",
            "{w}x{h}bb.jpg",
            "{w}x{h}ac.png",
            "{w}x{h}bb.{f}",
        ):
            with self.subTest(template=template):
                cover = Cover.from_metadata(
                    {"url": f"https://artwork.example.test/image/{template}?version=1"}
                )
                self.assertEqual(
                    cover.get_formatted_url(width="max", height="max"),
                    "https://artwork.example.test/image/10000x0w-999.jpg?version=1",
                )
                self.assertEqual(
                    cover.get_formatted_url(width="max", height="max", format="png"),
                    "https://artwork.example.test/image/10000x0w-999.png?version=1",
                )
        cover = Cover.from_metadata({"url": "https://example.test/{w}x{h}bb.jpg"})
        for width, height in (("max", 1200), (1200, "max"), ("MAX", "MAX")):
            with (
                self.subTest(width=width, height=height),
                self.assertRaises(ValueError),
            ):
                cover.get_formatted_url(width=width, height=height)
        with self.assertRaisesRegex(ValueError, "requires an Apple size template"):
            Cover("https://example.test/static.jpg").get_formatted_url(
                width="max", height="max"
            )

    async def test_lyrics_cached_separately_by_kind_and_locale(self):
        api = fake_api()
        song = Song.from_id("1559885421", api=api)
        lyrics = await song.get_lyrics()
        self.assertIsInstance(lyrics, Lyrics)
        self.assertFalse(lyrics.syllable)
        self.assertIs(lyrics, await song.get_lyrics())
        self.assertEqual(api.get_lyrics.await_count, 1)
        timed = await song.get_lyrics(syllable=True, lyrics_language="pt-BR")
        self.assertIsInstance(timed, Lyrics)
        self.assertTrue(timed.syllable)
        self.assertTrue(timed.is_syllable_synced)
        self.assertEqual(
            timed.to_lrc().splitlines()[0],
            "[00:01.20]<00:01.20>Hello <00:01.70>world",
        )
        self.assertEqual(timed.to_ttml(), TTML)
        self.assertEqual(
            timed.to_plain_text(), "Hello world\nAnother line\n\nUntimed line"
        )
        self.assertIn("00:00:01,200", timed.to_srt())
        self.assertIs(
            timed, await song.get_lyrics(syllable=True, lyrics_language="pt-BR")
        )
        api.get_syllable_lyrics.assert_awaited_once_with(
            "1559885421",
            language=None,
            lyrics_language="pt-BR",
            script=None,
            extend="ttmlLocalizations",
        )

    async def test_library_lyrics_resolve_catalog_and_missing_equivalent(self):
        api = fake_api()
        library_song = Song.from_metadata(
            {
                "id": "i.private",
                "type": "library-songs",
                "relationships": {"catalog": {"data": [{"id": "1559885421"}]}},
            },
            api=api,
        )
        self.assertIsInstance(await library_song.get_lyrics(), Lyrics)
        api.get_lyrics.assert_awaited_once_with("1559885421", language=None)
        self.assertEqual(
            (await library_song._get_assets())["results"]["assets"][0]["url"], "test"
        )
        api.get_assets.assert_awaited_once_with(
            "1559885421",
            kind="song",
            include_license_urls=True,
            hls_encryption="CBC",
            hls_profile="enhancedHls",
        )
        await library_song._get_webplayback()
        api.get_webplayback.assert_awaited_once_with("i.private", is_library=True)

        missing = Song.from_metadata(
            {"id": "i.missing", "type": "library-songs"}, api=api
        )
        api.get_library_song.return_value = {"data": [{"id": "i.missing"}]}
        with self.assertRaises(GamdlMediaError):
            await missing.get_lyrics()
        api.get_library_song.assert_awaited_once_with("i.missing")

    async def test_assets_and_webplayback_are_lazy_and_cached(self):
        api = fake_api()
        song = Song.from_id("1559885421", api=api)
        api.get_assets.assert_not_awaited()
        api.get_webplayback.assert_not_awaited()
        await song._get_assets(hls_profile="")
        await song._get_assets(hls_profile="")
        await song._get_assets(hls_profile="enhancedHls")
        self.assertEqual(api.get_assets.await_count, 2)
        await song._get_webplayback()
        await song._get_webplayback()
        api.get_webplayback.assert_awaited_once_with("1559885421", is_library=False)

    async def test_absent_lyrics_returns_none(self):
        api = fake_api()
        api.get_lyrics.return_value = {"data": []}
        song = Song.from_id("1559885421", api=api)
        self.assertIsNone(await song.get_lyrics())
        self.assertIsNone(await song.get_lyrics())
        api.get_lyrics.assert_awaited_once()

    async def test_no_lyrics_metadata_does_not_request_missing_resource(self):
        api = fake_api()
        song = Song.from_metadata(
            {
                **SONG_DATA,
                "attributes": {**SONG_DATA["attributes"], "hasLyrics": False},
            },
            api=api,
        )
        self.assertIsNone(await song.get_lyrics())
        self.assertIsNone(await song.get_lyrics(syllable=True))
        api.get_lyrics.assert_not_awaited()
        api.get_syllable_lyrics.assert_not_awaited()

    async def test_lyrics_endpoint_404_is_unavailable_not_download_failure(self):
        api = fake_api()
        api.get_lyrics.side_effect = GamdlApiResponseError(
            "No lyrics", service="apple_music", status_code=404
        )
        song = Song.from_id("1559885421", api=api)
        self.assertIsNone(await song.get_lyrics())
        self.assertIsNone(await song.get_lyrics())
        api.get_lyrics.assert_awaited_once()

    async def test_lyrics_other_http_failures_still_propagate(self):
        for exception in (
            GamdlApiResponseError("Server error", status_code=500),
            GamdlAuthenticationError("Forbidden", status_code=403),
            GamdlRateLimitError(),
        ):
            with self.subTest(exception=type(exception).__name__):
                api = fake_api()
                api.get_lyrics.side_effect = exception
                song = Song.from_id("1559885421", api=api)
                with self.assertRaises(type(exception)):
                    await song.get_lyrics()


class LyricsTests(unittest.TestCase):
    def test_parsed_stanzas_and_formats(self):
        lyrics = Lyrics.from_ttml(TTML)
        self.assertEqual(len(lyrics.stanzas), 2)
        self.assertEqual(len(lyrics.lines), 3)
        self.assertEqual(lyrics.language, "en")
        self.assertEqual(lyrics.lines[0].text, "Hello world")
        self.assertEqual((lyrics.lines[0].start, lyrics.lines[0].end), (1200, 2500))
        self.assertTrue(lyrics.is_synced)
        self.assertTrue(lyrics.is_syllable_synced)
        self.assertEqual(
            lyrics.to_plain_text(), "Hello world\nAnother line\n\nUntimed line"
        )
        self.assertEqual(
            lyrics.to_lrc(),
            "[00:01.20]Hello world\n[00:03.00]Another line\nUntimed line",
        )
        self.assertNotIn("<00:01.20>", lyrics.to_lrc())
        self.assertEqual(
            lyrics.to_srt().split("\n\n")[0],
            "1\n00:00:01,200 --> 00:00:02,500\nHello world",
        )
        self.assertEqual(lyrics.to_ttml(), TTML)

    def test_a2_enhanced_lrc_and_line_level_srt(self):
        lyrics = Lyrics.from_ttml(TTML, syllable=True)
        self.assertTrue(lyrics.is_syllable_synced)
        self.assertEqual(len(lyrics.stanzas), 2)
        self.assertEqual(
            lyrics.to_lrc(),
            "[00:01.20]<00:01.20>Hello <00:01.70>world\n"
            "[00:03.00]Another line\nUntimed line",
        )
        self.assertEqual(lyrics.to_ttml(), TTML)
        self.assertEqual(
            lyrics.to_plain_text(), "Hello world\nAnother line\n\nUntimed line"
        )
        self.assertIn("00:00:01,200", lyrics.to_srt())
        self.assertFalse(hasattr(lyrics, "to_enhanced_lrc"))

    def test_selected_format_conversion_and_strict_file_rules(self):
        lyrics = Lyrics.from_ttml(TTML, syllable=True)
        self.assertEqual(
            lyrics.render(LyricsFormat.LRC).splitlines()[0],
            "[00:01.20]Hello world",
        )
        self.assertEqual(
            lyrics.render(LyricsFormat.ENHANCED_LRC).splitlines()[0],
            "[00:01.20]<00:01.20>Hello <00:01.70>world",
        )
        self.assertEqual(lyrics.render("ttml"), TTML)
        self.assertEqual(lyrics.render("enhanced-ttml"), TTML)
        self.assertEqual(lyrics.render("text"), lyrics.to_plain_text())
        self.assertIn("00:00:01,200", lyrics.render("srt"))
        self.assertEqual(LyricsFormat.ENHANCED_LRC.extension, ".lrc")
        self.assertEqual(LyricsFormat.TTML.extension, ".ttml")
        self.assertEqual(LyricsFormat.ENHANCED_TTML.extension, ".ttml")

    def test_external_no_fallback_and_embedded_fallback(self):
        plain = Lyrics(stanzas=[[LyricsLine("Just words")]])
        for fmt in ("lrc", "enhanced-lrc", "srt", "ttml", "enhanced-ttml"):
            with self.subTest(format=fmt):
                with self.assertRaises(LyricsFormatUnavailableError):
                    plain.render(fmt)
                self.assertEqual(plain.render(fmt, embedded=True), "Just words")
        timed = Lyrics(stanzas=[[LyricsLine("Timed", start=1230)]])
        with self.assertRaises(LyricsFormatUnavailableError):
            timed.render("srt")
        self.assertEqual(timed.render("srt", embedded=True), "[00:01.23]Timed")
        self.assertEqual(timed.render("enhanced-lrc"), "[00:01.23]Timed")

    def test_enhanced_ttml_requires_syllable_endpoint_with_actual_timing(self):
        standard = Lyrics.from_ttml(TTML)
        self.assertTrue(standard.is_syllable_synced)
        with self.assertRaises(LyricsFormatUnavailableError):
            standard.render("enhanced-ttml")
        self.assertEqual(standard.render("ttml"), TTML)
        self.assertEqual(
            standard.render("enhanced-ttml", embedded=True),
            standard.to_lrc(enhanced=False),
        )

        line_only = Lyrics.from_ttml(
            '<tt><body><div><p begin="1s" end="2s">A line</p></div></body></tt>',
            syllable=True,
        )
        with self.assertRaises(LyricsFormatUnavailableError):
            line_only.render("enhanced-ttml")
        self.assertEqual(line_only.render("ttml"), line_only.source_ttml)

    def test_nested_timed_spans_never_duplicate_lyrics(self):
        # Apple's TTML can contain an untimed wrapper span around background
        # vocals; its timed children must be emitted exactly once, in order.
        ttml = (
            '<tt xmlns="http://www.w3.org/ns/ttml"><body><div>'
            '<p begin="1.00s" end="3.00s">'
            '<span begin="1.00s" end="1.30s">Say </span>'
            '<span role="background">'
            '<span begin="1.30s" end="1.70s">hello </span>'
            '<span begin="1.70s" end="2.20s">again</span>'
            "</span>"
            '<span begin="2.20s" end="3.00s"> now</span>'
            "</p></div></body></tt>"
        )
        lyrics = Lyrics.from_ttml(ttml, syllable=True)
        line = lyrics.lines[0]
        self.assertEqual(line.text, "Say hello again now")
        self.assertEqual(len(line.segments), 4)
        self.assertEqual([s.start for s in line.segments], [1000, 1300, 1700, 2200])
        self.assertEqual(
            lyrics.to_lrc(),
            "[00:01.00]<00:01.00>Say <00:01.30>hello <00:01.70>again<00:02.20> now",
        )
        self.assertEqual(lyrics.to_plain_text(), "Say hello again now")
        self.assertEqual(lyrics.to_ttml(), ttml)

    def test_mixed_timed_and_untimed_text_is_preserved(self):
        ttml = (
            '<tt><body><div><p begin="0.5s" end="2s">'
            'Unmarked <span begin="1s" end="1.5s">word</span> here'
            "</p></div></body></tt>"
        )
        lyrics = Lyrics.from_ttml(ttml, syllable=True)
        self.assertEqual(lyrics.lines[0].text, "Unmarked word here")
        self.assertEqual(lyrics.to_plain_text(), "Unmarked word here")
        self.assertEqual(lyrics.to_lrc(), "[00:00.50]Unmarked <00:01.00>word here")
        self.assertEqual(lyrics.to_ttml(), ttml)

    def test_line_only_mode_does_not_emit_syllable_timestamps(self):
        lyrics = Lyrics.from_ttml(TTML)
        self.assertTrue(lyrics.is_syllable_synced)  # timing is still parsed
        self.assertFalse(lyrics.syllable)
        self.assertEqual(lyrics.to_lrc().splitlines()[0], "[00:01.20]Hello world")
        self.assertTrue(lyrics.to_plain_text())
        self.assertTrue(lyrics.to_srt())

    def test_invalid_ttml_and_missing_ttml(self):
        with self.assertRaises(GamdlMediaError):
            Lyrics.from_ttml("<xml>")
        with self.assertRaises(GamdlMediaError):
            Lyrics.from_ttml("<not-tt />")
        with self.assertRaises(GamdlMediaError):
            Lyrics.from_ttml('<tt><div><p begin="-1s">Hello</p></div></tt>')
        with self.assertRaises(GamdlMediaError):
            Lyrics(stanzas=[]).to_ttml()


def make_tracks(*ids):
    return [
        {"id": item_id, "type": "songs", "attributes": {"name": f"Track {index}"}}
        for index, item_id in enumerate(ids)
    ]


class ResolverTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.api = fake_api()
        self.album_tracks = make_tracks("a", "b", "c")
        self.playlist_tracks = make_tracks("a", "a", "b")

        async def iter_album(_id, *, is_library=False):
            for item in self.album_tracks:
                yield item

        async def iter_playlist(_id, *, is_library=False):
            for item in self.playlist_tracks:
                yield item

        self.api.iter_album_tracks = Mock(side_effect=iter_album)
        self.api.iter_playlist_tracks = Mock(side_effect=iter_playlist)

    async def test_auto_selected_album_is_lazy_and_contextual(self):
        resolver = MediaResolver(self.api)
        self.assertEqual(resolver.auto_select, DEFAULT_AUTO_SELECT)
        iterator = resolver.from_album("album")
        self.api.iter_album_tracks.assert_not_called()
        items = [item async for item in iterator]
        self.assertEqual([m.id for m in items], ["a", "b", "c"])
        self.assertEqual([m.source.index for m in items], [0, 1, 2])
        self.assertEqual(items[0].source.id, "album")
        await items[0].get_metadata()
        self.api.get_song.assert_not_awaited()

    async def test_playlist_keeps_duplicate_entries(self):
        items = [x async for x in MediaResolver(self.api).from_playlist("playlist")]
        self.assertEqual([m.id for m in items], ["a", "a", "b"])
        self.assertIsNot(items[0], items[1])
        self.assertEqual(items[1].source.index, 1)

    async def test_required_selection_raises_without_fetching(self):
        resolver = MediaResolver(self.api, auto_select=[])
        with self.assertRaises(SelectionRequiredError) as raised:
            _ = [x async for x in resolver.from_album("album")]
        self.assertEqual(raised.exception.kind, "album_tracks")
        self.api.iter_album_tracks.assert_called_once()
        with self.assertRaises(SelectionRequiredError):
            _ = [x async for x in resolver.from_artist("artist")]
        with self.assertRaises(SelectionRequiredError):
            _ = [x async for x in resolver.from_library()]

    async def test_sync_selector_uses_occurrence_indices(self):
        captured = []

        def choose(request):
            captured.append(request)
            return [1, 1, 2]

        resolver = MediaResolver(self.api, selector=choose, auto_select=[])
        items = [x async for x in resolver.from_playlist("playlist")]
        self.assertEqual([x.id for x in items], ["a", "b"])
        self.assertEqual([x.source.index for x in items], [1, 2])
        self.assertEqual(captured[0].kind, SelectionKind.PLAYLIST_TRACKS)
        self.assertEqual(len(captured[0].options), 3)

    async def test_async_selector_and_invalid_choice(self):
        async def choose(request):
            return [2, 0]

        resolver = MediaResolver(self.api, selector=choose, auto_select=[])
        self.assertEqual([x.id async for x in resolver.from_album("album")], ["a", "c"])
        bad = MediaResolver(self.api, selector=lambda _: [99], auto_select=[])
        with self.assertRaises(ValueError):
            _ = [x async for x in bad.from_playlist("playlist")]
        unhashable = MediaResolver(self.api, selector=lambda _: [[1]], auto_select=[])
        with self.assertRaises(ValueError):
            _ = [x async for x in unhashable.from_playlist("playlist")]

    async def test_url_routing(self):
        resolver = MediaResolver(self.api)
        album_url = "https://music.apple.com/br/album/record/123456789"
        songs = [x async for x in resolver.from_url(album_url)]
        self.assertEqual(len(songs), 3)
        single = [x async for x in resolver.from_url(album_url + "?i=987654321")]
        self.assertEqual(single[0].id, "987654321")
        self.assertIsNone(single[0].source)
        video = [
            x
            async for x in resolver.from_url(
                "https://music.apple.com/br/music-video/name/123"
            )
        ]
        self.assertIsInstance(video[0], MusicVideo)
        with self.assertRaises(SelectionRequiredError):
            _ = [
                x
                async for x in resolver.from_url(
                    "https://music.apple.com/br/artist/rick/669771"
                )
            ]
        with self.assertRaises(UnsupportedMediaError):
            _ = [
                x
                async for x in resolver.from_url(
                    "https://example.test/br/song/nope/123"
                )
            ]


if __name__ == "__main__":
    unittest.main()
