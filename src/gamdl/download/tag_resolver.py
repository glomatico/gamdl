"""Lazy tag resolution, independent of MP4 atom encoding and file I/O."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, Any

from async_lru import alru_cache

from gamdl.api.exceptions import GamdlApiError, GamdlApiResponseError
from gamdl.media import Media, MusicVideo, Song, SongCodec, UploadedVideo

from .exceptions import TagResolutionError
from .tags import Tags

if TYPE_CHECKING:
    from gamdl.api import AppleMusicApi, ItunesApi


def _playback_asset(
    playback: dict[str, Any], *, track_id: str | None = None
) -> dict[str, Any]:
    """Find a usable playback metadata record without trusting asset order."""
    entries = playback.get("songList")
    if isinstance(entries, list):
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            if track_id is not None and str(entry.get("songId")) != track_id:
                continue
            assets = entry.get("assets")
            if not isinstance(assets, list):
                continue
            for asset in assets:
                metadata = asset.get("metadata") if isinstance(asset, dict) else None
                if (
                    isinstance(metadata, dict)
                    and isinstance(metadata.get("itemName"), str)
                    and metadata["itemName"]
                ):
                    return metadata
    raise TagResolutionError("Playback has no usable tag metadata")


def _number(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (ValueError, TypeError):
        return None


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


def _lookup_parts(
    payload: dict[str, Any],
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    entries = payload.get("results")
    if not isinstance(entries, list):
        return None, None
    track = next(
        (
            item
            for item in entries
            if isinstance(item, dict) and item.get("wrapperType") == "track"
        ),
        None,
    )
    collection = next(
        (
            item
            for item in entries
            if isinstance(item, dict) and item.get("wrapperType") == "collection"
        ),
        None,
    )
    return track, collection


class TagResolver:
    """Construct output-oriented Tags using lazy shared playback responses.

    For catalog songs, web codecs use web playback for both tags and streams;
    non-web codecs prefer direct Store playback when available.
    Without a codec hint, the same preference applies to callers that resolve
    metadata separately from stream selection. Music videos use only Store
    playback metadata. Song iTunes lookups are
    limited to optional album-date overrides.
    """

    def __init__(
        self,
        *,
        itunes_api: ItunesApi | None = None,
        use_album_date: bool = False,
    ) -> None:
        if use_album_date and itunes_api is None:
            raise ValueError("use_album_date requires an iTunes API")
        self.itunes_api = itunes_api
        self.use_album_date = use_album_date
        self._cache_key = object()
        # Album-wide reuse: a playlist/album may contain many songs sharing
        # an album ID. Bound to this resolver, not a global cache of `self`.
        self._album_release_date = alru_cache(maxsize=128, ttl=3600)(
            self._fetch_album_release_date
        )
        self._lyrics_album = alru_cache(maxsize=128, ttl=3600)(self._fetch_lyrics_album)

    async def _fetch_lyrics_album(
        self, api: AppleMusicApi, album_id: str
    ) -> tuple[dict[str, Any], int | None]:
        """Share catalog album naming data across lyrics-only tracks."""
        try:
            payload = await api.get_album(album_id)
        except GamdlApiResponseError as error:
            if error.status_code != 404:
                raise
            return {}, None
        items = payload.get("data") or []
        if not items:
            return {}, None
        album = items[0]
        relationship = album.get("relationships", {}).get("tracks", {})
        tracks = relationship.get("data") or []
        if relationship.get("next"):
            tracks = [track async for track in api.iter_album_tracks(album_id)]
        discs = [
            disc
            for track in tracks
            if (disc := _number(track.get("attributes", {}).get("discNumber")))
            is not None
        ]
        return album.get("attributes", {}), max(discs, default=None)

    async def get_lyrics_tags(self, song: Song) -> Tags:
        """Resolve filename fields from catalog data without playback access.

        Audio tags still use playback metadata. Lyrics-only downloads use the
        catalog instead, so unavailable streams or DRM cannot block lyrics.
        """

        async def load() -> Tags:
            catalog_id = await song._catalog_id()
            record = await song.get_metadata()
            # Collection/search resources often omit the album relationship.
            # Fetch catalog naming data rather than falling back to the track
            # artist for compilations or losing multi-disc filename selection.
            if song.is_library or "albums" not in record.get("relationships", {}):
                payload = await song.api.get_song(catalog_id, include="albums,artists")
                items = payload.get("data") or []
                if items:
                    record = items[0]
            attrs = record.get("attributes", {})
            relationships = record.get("relationships", {})
            albums = relationships.get("albums", {}).get("data") or []
            artists = relationships.get("artists", {}).get("data") or []
            album_id = albums[0].get("id") if albums else None
            album, disc_total = (
                await self._lyrics_album(song.api, album_id) if album_id else ({}, None)
            )
            return Tags(
                title=_text(attrs.get("name")),
                artist=_text(attrs.get("artistName")),
                album=_text(attrs.get("albumName")) or _text(album.get("name")),
                album_artist=_text(album.get("artistName"))
                or _text(attrs.get("artistName")),
                title_id=_number(catalog_id),
                artist_id=_number(artists[0].get("id")) if artists else None,
                album_id=_number(album_id),
                track_number=_number(attrs.get("trackNumber")),
                track_total=_number(album.get("trackCount")),
                disc_number=_number(attrs.get("discNumber")),
                disc_total=disc_total,
                release_date=_text(attrs.get("releaseDate")),
                composer=_text(attrs.get("composerName")),
                compilation=album.get("isCompilation"),
                media_type=1,
            )

        return await song._load(("lyrics_tags", self._cache_key), load)

    async def get_tags(self, media: Media, *, codec: SongCodec | None = None) -> Tags:
        """Resolve tags by actual song codec, sharing cached playback responses.

        ``codec=None`` retains Store-first metadata behavior for callers
        that do not select a stream themselves. Downloaders pass the selected
        codec so Web AAC always obtains tags from its own web playback.
        """
        if not isinstance(media, (Song, MusicVideo, UploadedVideo)):
            raise TagResolutionError(
                "Tag resolution is not supported for this media type"
            )
        song_source = None
        if isinstance(media, Song):
            codec = SongCodec(codec) if codec is not None else None
            if media.is_library or (codec is not None and codec.is_web):
                song_source = "web"
            elif media.api.supports_store_playback:
                song_source = "store"
            else:
                song_source = "web"

        async def load() -> Tags:
            if isinstance(media, Song):
                return await self._song_tags(media, source=song_source)
            if isinstance(media, UploadedVideo):
                return await self._uploaded_video_tags(media)
            return await self._video_tags(media)

        return await media._load(("download_tags", self._cache_key, song_source), load)

    async def _song_tags(self, song: Song, *, source: str | None) -> Tags:
        await song.ensure_streamable()
        if source == "store":
            playback = await song._get_store_playback()
        else:
            playback = await song._get_webplayback()
        tags = Tags.from_asset_metadata(
            _playback_asset(playback, track_id=song.id if source == "store" else None)
        )
        # Song tags come only from playback metadata. The optional album-date
        # override is the *sole* reason to query iTunes for a song.
        if not self.use_album_date or tags.album_id is None:
            return tags
        try:
            date = await self._album_release_date(tags.album_id)
        except GamdlApiError:
            # A temporary iTunes failure should not discard otherwise complete
            # playback tags, and must not become a cached lookup result.
            return tags
        return replace(tags, release_date=date) if date else tags

    async def _fetch_album_release_date(self, album_id: int) -> str | None:
        """Fetch only the album release date; never enrich other song fields."""
        assert self.itunes_api is not None
        lookup = await self.itunes_api.get_lookup_result(str(album_id))
        _, collection = _lookup_parts(lookup)
        return _text(collection.get("releaseDate")) if collection else None

    async def _video_tags(self, video: MusicVideo) -> Tags:
        await video.ensure_streamable()
        catalog_id = await video._catalog_id() if video.is_library else video.id
        playback = await video._get_store_playback()
        return Tags.from_asset_metadata(_playback_asset(playback, track_id=catalog_id))

    async def _uploaded_video_tags(self, video: UploadedVideo) -> Tags:
        """Uploaded videos have catalog metadata but no playback tag asset."""
        record = await video.get_metadata()
        attributes = record.get("attributes", {})
        if not isinstance(attributes, dict):
            attributes = {}
        name = _text(attributes.get("name"))
        if name is None:
            raise TagResolutionError("Uploaded video has no title")
        return Tags(
            title=name,
            artist=_text(attributes.get("artistName")),
            release_date=_text(attributes.get("uploadDate")),
            title_id=_number(record.get("id")),
            storefront=self.itunes_api.storefront_id if self.itunes_api else None,
            media_type=6,
        )
