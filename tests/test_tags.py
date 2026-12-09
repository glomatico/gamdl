"""Offline contracts for playback tag resolution and optional album dates."""

import asyncio
import unittest
from unittest.mock import AsyncMock, Mock

from gamdl.api.exceptions import GamdlApiResponseError
from gamdl.download import TagResolutionError, TagResolver, Tags
from gamdl.download.tags import DEFAULT_DATE_TAG_TEMPLATE, format_date_tag
from gamdl.media import MusicVideo, Song, SongCodec, StreamOrigin, UploadedVideo
from gamdl.media.song.stream import SongStreamResolver
from tests.test_media import PLAYBACK_TAG_DATA, SONG_DATA, VIDEO_DATA, fake_api


def store_payload(data=None):
    return {
        "songList": [
            {
                "songId": 1559885421,
                "hls-playlist-url": "https://cdn.example.test/master.m3u8",
                "assets": [{"metadata": data or PLAYBACK_TAG_DATA}],
            }
        ]
    }


def enable_store(api, *, payload=None):
    api.supports_store_playback = True
    api.get_playback = AsyncMock(return_value=payload or store_payload())
    return api


def fake_itunes(*, track=None, collection=None, page=None):
    itunes = Mock()
    itunes.storefront_id = 143441
    records = ([track] if track is not None else []) + (
        [collection] if collection is not None else []
    )
    itunes.get_lookup_result = AsyncMock(return_value={"results": records})
    itunes.get_itunes_page = AsyncMock(
        return_value={
            "storePlatformData": {
                "product-dv": {
                    "results": {
                        "299199411": page
                        or {
                            "collectionId": 1559885420,
                            "copyright": "Copyright test",
                            "genres": [{"genreId": 14}],
                        }
                    }
                }
            }
        }
    )
    return itunes


VIDEO_TRACK = {
    "wrapperType": "track",
    "trackName": "Never Gonna Give You Up",
    "artistName": "Rick Astley",
    "artistId": 669771,
    "releaseDate": "1987-07-27T00:00:00Z",
    "primaryGenreName": "Pop",
    "trackExplicitness": "notExplicit",
    "trackNumber": 1,
    "trackCount": 10,
    "discNumber": 1,
    "discCount": 1,
}
VIDEO_COLLECTION = {
    "wrapperType": "collection",
    "collectionName": "Whenever You Need Somebody",
    "collectionId": 1559885420,
    "artistName": "Rick Astley",
    "releaseDate": "1987-07-27T00:00:00Z",
}


class TagModelTests(unittest.TestCase):
    def test_legacy_date_tag_template_and_partial_dates(self):
        self.assertEqual(DEFAULT_DATE_TAG_TEMPLATE, "%Y-%m-%dT%H:%M:%SZ")
        self.assertEqual(
            format_date_tag("1990-04-12", DEFAULT_DATE_TAG_TEMPLATE),
            "1990-04-12T00:00:00Z",
        )
        self.assertEqual(
            format_date_tag("2020-03-04T12:34:56Z", DEFAULT_DATE_TAG_TEMPLATE),
            "2020-03-04T12:34:56Z",
        )
        self.assertEqual(format_date_tag("1990-04-12", "%Y"), "1990")
        self.assertEqual(format_date_tag("1990-04", "%Y/%m/%d"), "1990/04/01")
        self.assertEqual(format_date_tag("1990", "%Y-%m"), "1990-01")
        self.assertEqual(format_date_tag("not-a-date", "%Y"), "not-a-date")
        self.assertIsNone(format_date_tag(None, "%Y"))
        for invalid in ("", " ", None, False, 123):
            with (
                self.subTest(invalid=invalid),
                self.assertRaisesRegex(ValueError, "date_tag_template"),
            ):
                format_date_tag("2020-01-01", invalid)

    def test_playback_asset_normalization_and_media_types(self):
        tags = Tags.from_asset_metadata(PLAYBACK_TAG_DATA)
        self.assertEqual(tags.title, "Never Gonna Give You Up")
        self.assertEqual(tags.artist_id, 669771)
        self.assertEqual(tags.album_id, 1559885420)
        self.assertEqual(tags.track_total, 10)
        self.assertEqual(tags.genre, ("Pop",))
        self.assertEqual(tags.xid, PLAYBACK_TAG_DATA["xid"])
        self.assertIs(tags.explicit, False)
        self.assertEqual((tags.media_type, tags.rating), (1, 0))
        video = Tags.from_asset_metadata(
            {
                **PLAYBACK_TAG_DATA,
                "kind": "music-video",
                "explicit": 1,
            }
        )
        self.assertEqual((video.media_type, video.rating), (6, 1))

    def test_flag_parsing_and_missing_title(self):
        tags = Tags.from_asset_metadata(
            {
                **PLAYBACK_TAG_DATA,
                "compilation": "0",
                "gapless": "1",
            }
        )
        self.assertIs(tags.compilation, False)
        self.assertIs(tags.gapless, True)
        with self.assertRaises(TagResolutionError):
            Tags.from_asset_metadata({"artistName": "Some artist"})
        with self.assertRaisesRegex(TagResolutionError, "numeric tag"):
            Tags.from_asset_metadata(
                {
                    **PLAYBACK_TAG_DATA,
                    "albumId": "not-a-number",
                    "playlistId": "not-a-number",
                }
            )


class TagResolverTests(unittest.IsolatedAsyncioTestCase):
    async def test_store_stream_and_tags_share_one_matching_playback_request(self):
        api = fake_api()
        api.supports_store_playback = True
        api.get_playback = AsyncMock(
            return_value={
                "songList": [
                    {
                        "songId": 222,
                        "assets": [{"metadata": {"itemName": "Wrong song"}}],
                    },
                    {
                        "songId": 1559885421,
                        "mp-hls-playlist-url": "https://cdn.example.test/master",
                        "assets": [
                            {
                                "metadata": {
                                    **PLAYBACK_TAG_DATA,
                                    "itemName": "Store title",
                                }
                            }
                        ],
                    },
                ]
            }
        )
        song = Song.from_id("1559885421", api=api)
        resolver = TagResolver()
        source, tags = await asyncio.gather(
            SongStreamResolver(song)._store_hls_source(),
            resolver.get_tags(song, codec=SongCodec.AAC),
        )
        self.assertEqual(source[1], StreamOrigin.STORE_HLS)
        self.assertEqual(tags.title, "Store title")
        self.assertIs(tags, await resolver.get_tags(song, codec=SongCodec.ALAC))
        api.get_playback.assert_awaited_once_with("1559885421")
        api.get_webplayback.assert_not_awaited()
        web_tags = await resolver.get_tags(song, codec=SongCodec.AAC_WEB)
        self.assertEqual(web_tags.title, PLAYBACK_TAG_DATA["itemName"])
        api.get_playback.assert_awaited_once()

    async def test_store_tags_never_take_an_unmatched_songs_metadata(self):
        api = fake_api()
        api.supports_store_playback = True
        api.get_playback = AsyncMock(
            return_value={
                "songList": [
                    {"songId": 222, "assets": [{"metadata": PLAYBACK_TAG_DATA}]},
                    {"songId": 1559885421, "assets": []},
                ]
            }
        )
        song = Song.from_id("1559885421", api=api)
        with self.assertRaisesRegex(TagResolutionError, "no usable tag metadata"):
            await TagResolver().get_tags(song)
        api.get_webplayback.assert_not_awaited()

    async def test_song_uses_webplayback_without_catalog_and_memoizes(self):
        api = fake_api()
        song = Song.from_id(SONG_DATA["id"], api=api)
        resolver = TagResolver()
        api.get_webplayback.assert_not_awaited()
        tags = await resolver.get_tags(song)
        self.assertIs(tags, await resolver.get_tags(song))
        self.assertEqual(tags.title, PLAYBACK_TAG_DATA["itemName"])
        api.get_webplayback.assert_awaited_once_with(song.id, is_library=False)
        api.get_song.assert_awaited_once_with(song.id)

    async def test_concurrent_webplayback_and_tag_requests_share_fetch(self):
        api = fake_api()
        song = Song.from_id("1559885421", api=api)
        result, tags = await asyncio.gather(
            song._get_webplayback(),
            TagResolver().get_tags(song),
        )
        self.assertEqual(
            result["songList"][0]["assets"][0]["metadata"]["itemName"], tags.title
        )
        api.get_webplayback.assert_awaited_once()

    async def test_store_metadata_preferred_and_reused_after_stream_discovery(self):
        api = fake_api()
        store = enable_store(
            api,
            payload=store_payload(
                {
                    **PLAYBACK_TAG_DATA,
                    "itemName": "Store Title",
                }
            ),
        )
        song = Song.from_id("1559885421", api=api)
        stream_resolver = SongStreamResolver(song)
        self.assertIsNotNone(await stream_resolver._store_hls_source())
        tags = await TagResolver().get_tags(song)
        self.assertEqual(tags.title, "Store Title")
        store.get_playback.assert_awaited_once_with(song.id)
        api.get_webplayback.assert_not_awaited()

    async def test_store_missing_metadata_does_not_fall_back_to_webplayback(self):
        api = fake_api()
        store = enable_store(api, payload={"songList": [{"assets": [{}]}]})
        song = Song.from_id("1559885421", api=api)
        with self.assertRaisesRegex(TagResolutionError, "no usable tag metadata"):
            await TagResolver().get_tags(song, codec=SongCodec.AAC)
        api.get_webplayback.assert_not_awaited()

    async def test_store_api_failure_does_not_fall_back(self):
        api = fake_api()
        store = enable_store(
            api,
        )
        store.get_playback.side_effect = GamdlApiResponseError("unavailable")
        song = Song.from_id("1559885421", api=api)
        with self.assertRaisesRegex(GamdlApiResponseError, "unavailable"):
            await TagResolver().get_tags(song, codec=SongCodec.ALAC_HIRES)
        api.get_webplayback.assert_not_awaited()

    async def test_web_codecs_use_webplayback_even_with_store(self):
        api = fake_api()
        store = enable_store(
            api,
            payload=store_payload({**PLAYBACK_TAG_DATA, "itemName": "Only in Store"}),
        )
        song = Song.from_id("1559885421", api=api)
        resolver = TagResolver()
        web = await resolver.get_tags(song, codec=SongCodec.AAC_WEB)
        he_web = await resolver.get_tags(song, codec=SongCodec.AAC_HE_WEB)
        self.assertIs(web, he_web)
        self.assertEqual(web.title, PLAYBACK_TAG_DATA["itemName"])
        api.get_webplayback.assert_awaited_once()

    async def test_web_audio_and_tags_share_one_webplayback_request(self):
        api = fake_api()
        api.get_webplayback.return_value["songList"][0]["assets"].append(
            {"flavor": "28:ctrp256", "URL": "https://cdn.example.test/aac.m4a"}
        )
        store = enable_store(
            api,
        )
        song = Song.from_id("1559885421", api=api)
        stream = await song.get_stream(codec=SongCodec.AAC_WEB)
        tags = await TagResolver().get_tags(song, codec=stream.codec)
        self.assertEqual(tags.title, PLAYBACK_TAG_DATA["itemName"])
        self.assertEqual(stream.codec, SongCodec.AAC_WEB)
        api.get_webplayback.assert_awaited_once()
        api.get_assets.assert_not_awaited()

    async def test_same_song_web_and_store_tags_are_cached_separately(self):
        api = fake_api()
        store = enable_store(
            api,
            payload=store_payload({**PLAYBACK_TAG_DATA, "itemName": "Only in Store"}),
        )
        song = Song.from_id("1559885421", api=api)
        resolver = TagResolver()
        web = await resolver.get_tags(song, codec=SongCodec.AAC_WEB)
        store_tags = await resolver.get_tags(song, codec=SongCodec.AAC)
        self.assertEqual(web.title, PLAYBACK_TAG_DATA["itemName"])
        self.assertEqual(store_tags.title, "Only in Store")
        self.assertIs(
            store_tags, await resolver.get_tags(song, codec=SongCodec.ALAC_HIRES)
        )
        store.get_playback.assert_awaited_once_with(song.id)
        api.get_webplayback.assert_awaited_once()

    async def test_nonweb_codec_without_store_uses_webplayback_tags(self):
        api = fake_api()
        song = Song.from_id("1559885421", api=api)
        tags = await TagResolver().get_tags(song, codec=SongCodec.AAC)
        self.assertEqual(tags.title, PLAYBACK_TAG_DATA["itemName"])
        api.get_webplayback.assert_awaited_once()

    async def test_library_song_uses_webplayback_not_store(self):
        api = fake_api()
        store = enable_store(
            api,
        )
        song = Song.from_id("i.private", api=api, is_library=True)
        tags = await TagResolver().get_tags(song)
        self.assertEqual(tags.title, PLAYBACK_TAG_DATA["itemName"])
        api.get_webplayback.assert_awaited_once_with("i.private", is_library=True)

    async def test_missing_webplayback_data_retries_after_invalidate(self):
        api = fake_api()
        song = Song.from_id("1559885421", api=api)
        resolver = TagResolver()
        api.get_webplayback.return_value = {"songList": []}
        with self.assertRaises(TagResolutionError):
            await resolver.get_tags(song)
        song.invalidate()
        api.get_webplayback.return_value = {
            "songList": [{"assets": [{"metadata": PLAYBACK_TAG_DATA}]}]
        }
        self.assertEqual(
            (await resolver.get_tags(song)).title, "Never Gonna Give You Up"
        )
        self.assertEqual(api.get_webplayback.await_count, 2)

    async def test_song_does_not_fetch_optional_itunes_when_already_complete(self):
        itunes = fake_itunes(collection=VIDEO_COLLECTION)
        tags = await TagResolver(itunes_api=itunes).get_tags(
            Song.from_id("1559885421", api=fake_api())
        )
        self.assertEqual(tags.album, "Whenever You Need Somebody")
        itunes.get_lookup_result.assert_not_awaited()

    async def test_song_never_enriches_missing_tags_from_itunes_by_default(self):
        api = fake_api()
        api.get_webplayback.return_value = {
            "songList": [
                {
                    "assets": [
                        {
                            "metadata": {
                                **PLAYBACK_TAG_DATA,
                                "playlistName": None,
                                "releaseDate": "1990-01-01",
                                "trackCount": None,
                            }
                        }
                    ]
                }
            ]
        }
        itunes = fake_itunes(track=VIDEO_TRACK, collection=VIDEO_COLLECTION)
        tags = await TagResolver(itunes_api=itunes).get_tags(
            Song.from_id("1559885421", api=api)
        )
        self.assertIsNone(tags.album)
        self.assertIsNone(tags.track_total)
        self.assertEqual(tags.release_date, "1990-01-01")
        itunes.get_lookup_result.assert_not_awaited()

    async def test_use_album_date_overrides_only_date_not_other_tags(self):
        api = fake_api()
        api.get_webplayback.return_value = {
            "songList": [
                {
                    "assets": [
                        {
                            "metadata": {
                                **PLAYBACK_TAG_DATA,
                                "playlistName": None,
                                "trackCount": None,
                                "releaseDate": "1990-01-01",
                            }
                        }
                    ]
                }
            ]
        }
        itunes = fake_itunes(track=VIDEO_TRACK, collection=VIDEO_COLLECTION)
        tags = await TagResolver(itunes_api=itunes, use_album_date=True).get_tags(
            Song.from_id("1559885421", api=api)
        )
        self.assertIsNone(tags.album)
        self.assertIsNone(tags.track_total)
        self.assertEqual(tags.release_date, VIDEO_COLLECTION["releaseDate"])
        itunes.get_lookup_result.assert_awaited_once_with("1559885420")

    async def test_use_album_date_requires_itunes_api(self):
        with self.assertRaisesRegex(ValueError, "requires an iTunes API"):
            TagResolver(use_album_date=True)

    async def test_use_album_date_without_album_id_uses_playback_date(self):
        api = fake_api()
        api.get_webplayback.return_value = {
            "songList": [
                {
                    "assets": [
                        {
                            "metadata": {
                                **PLAYBACK_TAG_DATA,
                                "playlistId": None,
                                "releaseDate": "1990-01-01",
                            }
                        }
                    ]
                }
            ]
        }
        itunes = fake_itunes(collection=VIDEO_COLLECTION)
        tags = await TagResolver(itunes_api=itunes, use_album_date=True).get_tags(
            Song.from_id("1559885421", api=api)
        )
        self.assertEqual(tags.release_date, "1990-01-01")
        itunes.get_lookup_result.assert_not_awaited()

    async def test_use_album_date_without_itunes_result_preserves_playback_date(self):
        itunes = fake_itunes()
        tags = await TagResolver(itunes_api=itunes, use_album_date=True).get_tags(
            Song.from_id("1559885421", api=fake_api())
        )
        self.assertEqual(tags.release_date, PLAYBACK_TAG_DATA["releaseDate"])
        itunes.get_lookup_result.assert_awaited_once_with("1559885420")

    async def test_use_album_date_caches_lookup_across_song_instances(self):
        api = fake_api()
        itunes = fake_itunes(collection=VIDEO_COLLECTION)
        resolver = TagResolver(itunes_api=itunes, use_album_date=True)
        first, second = await asyncio.gather(
            resolver.get_tags(Song.from_id("1559885421", api=api)),
            resolver.get_tags(Song.from_id("1559885422", api=api)),
        )
        self.assertEqual(first.release_date, VIDEO_COLLECTION["releaseDate"])
        self.assertEqual(second.release_date, VIDEO_COLLECTION["releaseDate"])
        itunes.get_lookup_result.assert_awaited_once_with("1559885420")

    async def test_album_date_lookup_failure_keeps_song_tags_and_is_retryable(self):
        itunes = fake_itunes(collection=VIDEO_COLLECTION)
        itunes.get_lookup_result.side_effect = [
            GamdlApiResponseError("iTunes unavailable"),
            {"results": [VIDEO_COLLECTION]},
        ]
        resolver = TagResolver(itunes_api=itunes, use_album_date=True)
        first = await resolver.get_tags(Song.from_id("1559885421", api=fake_api()))
        second = await resolver.get_tags(Song.from_id("1559885422", api=fake_api()))
        self.assertEqual(first.release_date, PLAYBACK_TAG_DATA["releaseDate"])
        self.assertEqual(second.release_date, VIDEO_COLLECTION["releaseDate"])
        self.assertEqual(itunes.get_lookup_result.await_count, 2)

    async def test_video_tags_use_only_matching_store_asset_and_cache_playback(self):
        data = {
            **PLAYBACK_TAG_DATA,
            "itemId": "299199411",
            "kind": "music-video",
            "compilation": True,
        }
        payload = store_payload(data)
        payload["songList"].insert(0, store_payload()["songList"][0])
        payload["songList"][1]["songId"] = 299199411
        payload["songList"][1]["assets"].insert(0, {})
        api = enable_store(fake_api(), payload=payload)
        api.get_album = AsyncMock()
        itunes = fake_itunes(track=VIDEO_TRACK, collection=VIDEO_COLLECTION)
        video = MusicVideo.from_id("299199411", api=api)
        # Even the song-only album-date option must not enrich video tags.
        tags = await TagResolver(itunes_api=itunes, use_album_date=True).get_tags(video)
        self.assertEqual(tags, Tags.from_asset_metadata(data))
        self.assertEqual(tags.media_type, 6)
        self.assertEqual(await TagResolver().get_tags(video), tags)
        api.get_playback.assert_awaited_once_with("299199411")
        api.get_album.assert_not_awaited()
        api.get_webplayback.assert_not_awaited()
        itunes.get_itunes_page.assert_not_awaited()
        itunes.get_lookup_result.assert_not_awaited()

    async def test_library_video_tags_use_catalog_id(self):
        payload = store_payload({**PLAYBACK_TAG_DATA, "kind": "music-video"})
        payload["songList"][0]["songId"] = "299199411"
        api = enable_store(fake_api(), payload=payload)
        api.get_library_music_video = AsyncMock(
            return_value={
                "data": [
                    {
                        **VIDEO_DATA,
                        "id": "i.video",
                        "type": "library-music-videos",
                        "relationships": {"catalog": {"data": [{"id": "299199411"}]}},
                    }
                ]
            }
        )
        video = MusicVideo.from_id("i.video", api=api, is_library=True)
        tags = await TagResolver().get_tags(video)
        self.assertEqual(tags.media_type, 6)
        api.get_playback.assert_awaited_once_with("299199411")

    async def test_video_missing_fields_are_not_enriched(self):
        payload = store_payload({"itemName": "Store title", "kind": "music-video"})
        payload["songList"][0]["songId"] = "299199411"
        api = enable_store(fake_api(), payload=payload)
        tags = await TagResolver().get_tags(MusicVideo.from_id("299199411", api=api))
        self.assertEqual(tags.title, "Store title")
        self.assertIsNone(tags.album)
        self.assertIsNone(tags.artist)
        self.assertIsNone(tags.title_id)

    async def test_video_invalid_or_unrelated_metadata_does_not_fall_back(self):
        for payload in (
            {},
            store_payload(),
            {
                "songList": [
                    {
                        "songId": "299199411",
                        "assets": [{"metadata": {"itemName": None}}],
                    }
                ]
            },
        ):
            with self.subTest(payload=payload):
                api = enable_store(fake_api())
                api.get_playback.return_value = payload
                itunes = fake_itunes(track=VIDEO_TRACK)
                with self.assertRaisesRegex(
                    TagResolutionError, "no usable tag metadata"
                ):
                    await TagResolver(itunes_api=itunes).get_tags(
                        MusicVideo.from_id("299199411", api=api)
                    )
                itunes.get_itunes_page.assert_not_awaited()
                itunes.get_lookup_result.assert_not_awaited()

    async def test_video_playback_failure_propagates_without_itunes_fallback(self):
        api = enable_store(fake_api())
        api.get_playback.side_effect = GamdlApiResponseError("Store unavailable")
        itunes = fake_itunes(track=VIDEO_TRACK)
        with self.assertRaisesRegex(GamdlApiResponseError, "Store unavailable"):
            await TagResolver(itunes_api=itunes).get_tags(
                MusicVideo.from_id("299199411", api=api)
            )
        itunes.get_itunes_page.assert_not_awaited()
        itunes.get_lookup_result.assert_not_awaited()

    async def test_uploaded_video_not_in_scope(self):
        uploaded = UploadedVideo.from_id("2", api=fake_api())
        with self.assertRaises(TagResolutionError):
            await TagResolver().get_tags(uploaded)
