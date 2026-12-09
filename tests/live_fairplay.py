"""Verify a Wrapper-free, tagged download using one saved Apple Account login.

    uv run --no-sync python -m tests.live_fairplay \
        --state-path ~/.gamdl/apple-auth-probe.json --codec alac

Requires ffprobe and ffmpeg for independent metadata and full decode checks.
No credentials, signed URLs, challenges or licenses are printed or saved.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import tempfile
from pathlib import Path

from gamdl.api import AppleMusicApi
from gamdl.download import Downloader
from gamdl.download.enums import DecryptionMethod
from gamdl.drm import Drm
from gamdl.media import Song, SongCodec, StreamOrigin

from .live_apple_auth import ProbeError, stage


async def command(*arguments: str) -> bytes:
    process = await asyncio.create_subprocess_exec(
        *arguments, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
    )
    try:
        stdout, _stderr = await asyncio.wait_for(process.communicate(), 300)
    except BaseException:
        if process.returncode is None:
            process.kill()
        await process.wait()
        raise
    if process.returncode != 0:
        raise ProbeError(f"Media validation failed (exit {process.returncode})")
    return stdout


async def probe(state: Path, track_id: str, codec: SongCodec, directory: Path) -> None:
    with stage("Restore saved SDK login without prompts"):
        api = await AppleMusicApi.from_apple_auth(state)
    async with api:
        song = Song.from_id(track_id, api=api)
        with stage("Select matching Store rendition"):
            stream = await song.get_stream(codec=codec, client=api.http.client)
            if stream.origin != StreamOrigin.STORE_HLS or stream.media_id != track_id:
                raise ProbeError("The selected rendition did not match Store playback")
        with stage("License, download, decrypt, mux and tag without Wrapper"):
            output = directory / f"{track_id}-{codec.value}.m4a"
            result = await Downloader(
                drm=Drm.from_fairplay(api), client=api.http.client
            ).download(
                song,
                output,
                codec=codec,
                include_cover=False,
                exclude_tags=("lyrics",),
                overwrite=True,
            )
            if result.decryption_methods != (DecryptionMethod.FAIRPLAY,):
                raise ProbeError("The download did not use direct FairPlay licensing")
        with stage("Independently inspect audio and tags"):
            document = json.loads(
                await command(
                    "ffprobe",
                    "-v",
                    "error",
                    "-show_entries",
                    "stream=codec_name,sample_rate,channels:format=duration:format_tags=title,artist,album",
                    "-of",
                    "json",
                    str(output),
                )
            )
            tracks = document.get("streams", [])
            tags = document.get("format", {}).get("tags", {})
            if len(tracks) != 1 or not tracks[0].get("codec_name"):
                raise ProbeError("Expected one recognized audio track")
            if not all(tags.get(name) for name in ("title", "artist", "album")):
                raise ProbeError("Missing title/artist/album tags")
            if float(document["format"].get("duration", 0)) <= 0:
                raise ProbeError("Invalid audio duration")
        with stage("Decode the entire downloaded track"):
            await command(
                "ffmpeg", "-v", "error", "-xerror", "-i", str(output), "-f", "null", "-"
            )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-path", "--state-dir", required=True, type=Path)
    parser.add_argument("--track-id", default="1559885421")
    parser.add_argument("--codec", choices=[c.value for c in SongCodec], default="alac")
    parser.add_argument("--output-dir", type=Path, help="Keep the validated audio here")
    args = parser.parse_args()
    if not re.fullmatch(r"[0-9]{1,20}", args.track_id):
        parser.error("--track-id must be numeric")
    try:
        with tempfile.TemporaryDirectory(prefix="gamdl-fairplay-") as scratch:
            output = args.output_dir or Path(scratch)
            output.mkdir(parents=True, exist_ok=True)
            asyncio.run(
                probe(
                    args.state_path.expanduser(),
                    args.track_id,
                    SongCodec(args.codec),
                    output,
                )
            )
    except ProbeError as error:
        parser.exit(1, f"{error}\n")
    except Exception as error:
        parser.exit(1, f"FairPlay check failed ({type(error).__name__}).\n")
    print("Wrapper-free download and full audio decode passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
