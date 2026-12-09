"""Check AppleMusicApi sign-in, saved-session reuse and direct Store playback.

    uv run --locked python -m tests.live_apple_auth

Pass --state-path to reuse an account file; otherwise a temporary device is created.
Add --lease to explicitly check lease-start before track dispatch.
"""

from __future__ import annotations

import argparse
import asyncio
import re
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

from gamdl.api import AppleMusicApi
from gamdl.api.exceptions import AppleStoreError
from gamdl.cli.prompts import ask_text, interactive
from gamdl.download.tag_resolver import TagResolver
from gamdl.media import Song, SongCodec, StreamOrigin
from gamdl.media.song.stream import dispatch_hls_master_url
from gamdl.media.stream import GENERIC_FAIRPLAY_URI, StreamTransport
from gamdl.transport.public import is_public_https_url


class ProbeError(Exception):
    """Only fixed diagnostics and numeric status codes may reach the terminal."""


@contextmanager
def stage(name: str):
    try:
        yield
    except (ProbeError, AppleStoreError) as error:
        raise ProbeError(f"{name}: {error}") from None
    except Exception as error:
        status = getattr(error, "status_code", None)
        detail = f"HTTP {status}" if type(status) is int else type(error).__name__
        raise ProbeError(f"{name}: {detail}") from None
    print(f"{name}: OK", flush=True)


async def credentials() -> tuple[str, str]:
    if not interactive():
        raise ProbeError("First sign-in requires a local interactive terminal")
    return await ask_text("Apple Account email:"), await ask_text(
        "Password:", password=True
    )


async def two_factor() -> str:
    return (await ask_text("Apple verification code:", password=True)).strip()


async def check_store_playback(api: AppleMusicApi, track_id: str) -> None:
    reply = await api.get_playback(track_id)
    url = dispatch_hls_master_url(reply, track_id)
    if url is None:
        raise ProbeError("No HTTPS HLS playlist for the requested song")
    if not (await StreamTransport().get_manifest(url)).playlists:
        raise ProbeError("The dispatch URL did not return an HLS master playlist")


async def check_store_stream(api: AppleMusicApi, track_id: str) -> None:
    song = Song.from_id(track_id, api=api)
    stream = await song.get_stream(
        codec_priority=(SongCodec.ALAC, SongCodec.ATMOS, SongCodec.AAC),
        client=api.http.client,
    )
    if stream.media_id != track_id or stream.origin != StreamOrigin.STORE_HLS:
        raise ProbeError(
            "The selected stream did not come from this song's Store playback"
        )
    uri = (await stream.get_drm_info()).fairplay_streaming
    if (
        not isinstance(uri, str)
        or not uri.startswith("skd://")
        or not urlsplit(uri).hostname
        or uri == GENERIC_FAIRPLAY_URI
    ):
        raise ProbeError("The rendition did not supply a track-specific key URI")
    tags = await TagResolver().get_tags(song, codec=stream.codec)
    if tags.title_id != int(track_id) or not all((tags.title, tags.artist, tags.album)):
        raise ProbeError("Store tags did not identify the requested song")


async def check_amp(api: AppleMusicApi, track_id: str) -> None:
    with stage("Apple Music account and subscription"):
        if not api.active_subscription:
            raise ProbeError("No active Apple Music subscription was confirmed")
        if not re.fullmatch(r"[a-zA-Z]{2}", api.storefront):
            raise ProbeError("Account response omitted the storefront")
    with stage("Personal library"):
        page = await api.get_library_songs(limit=1)
        if not isinstance(page.get("data"), list):
            raise ProbeError("Invalid library response")
    with stage("Assets playback"):
        assets = (await api.get_assets(track_id))["results"]["assets"]
        if not any(is_public_https_url(asset.get("url")) for asset in assets):
            raise ProbeError("No playable asset")
    with stage("Web playback"):
        song = (await api.get_webplayback(track_id))["songList"][0]
        if str(song.get("songId")) != track_id or not any(
            is_public_https_url(asset.get("URL")) for asset in song.get("assets", [])
        ):
            raise ProbeError("No playable web asset for the requested song")


async def probe(state_path: Path, track_id: str, *, with_lease: bool = False) -> None:
    with stage("Apple Account sign-in or restore"):
        async with await AppleMusicApi.from_apple_auth(
            state_path, get_credentials=credentials, get_2fa_code=two_factor
        ):
            pass
    # No callbacks on reopen: another login would invalidate this check.
    with stage("Reopen saved Apple Account through AppleMusicApi"):
        api = await AppleMusicApi.from_apple_auth(state_path)
    async with api:
        failures = []
        try:
            if with_lease:
                with stage("Start Store playback lease"):
                    await api.start_playback_lease()
            with stage("Direct Store playback and matching HLS master"):
                await check_store_playback(api, track_id)
            with stage("Store HLS stream, tags and context inputs"):
                await check_store_stream(api, track_id)
        except ProbeError as error:
            failures.append(str(error))
        try:
            await check_amp(api, track_id)
        except ProbeError as error:
            failures.append(str(error))
        if failures:
            raise ProbeError("\n".join(failures))


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--state-path",
        "--state-dir",
        type=Path,
        help="Keep the private account file here",
    )
    parser.add_argument("--track-id", default="1559885421", help="Catalog song ID")
    parser.add_argument(
        "--lease", action="store_true", help="Request a playback lease before dispatch"
    )
    args = parser.parse_args()
    if not re.fullmatch(r"[0-9]{1,20}", args.track_id):
        parser.error("--track-id must be a numeric catalog song ID (up to 20 digits)")
    try:
        with tempfile.TemporaryDirectory(prefix="gamdl-apple-auth-") as scratch:
            state = (
                args.state_path.expanduser()
                if args.state_path
                else Path(scratch) / "account.json"
            )
            asyncio.run(probe(state, args.track_id, with_lease=args.lease))
    except (ProbeError, AppleStoreError) as error:
        parser.exit(1, f"{error}\n")
    except KeyboardInterrupt:
        parser.exit(1, "Cancelled.\n")
    except Exception as error:
        parser.exit(1, f"Apple Account check failed ({type(error).__name__}).\n")
    print(
        "AppleMusicApi checks passed. Use tests.live_fairplay to verify a full download."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
