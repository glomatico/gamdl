"""Non-fatal account and codec configuration warnings."""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING

from gamdl.drm import Drm, DrmBackend
from gamdl.media import SongCodec

if TYPE_CHECKING:
    from rich.console import Console

    from gamdl.api import AppleMusicApi


def warn_alac_without_kotone(
    output: Console, *, disable_kotone: bool, codecs: Iterable[str]
) -> bool:
    """Warn only when a configured or interactively selected codec is lossless."""
    if not disable_kotone or not any(
        codec in {SongCodec.ALAC, SongCodec.ALAC_HIRES, SongCodec.ALAC_LOSSLESS}
        for codec in codecs
    ):
        return False
    output.print(
        "[yellow]![/yellow] Kotone is disabled. ALAC may be unavailable through "
        "Widevine/PlayReady because Apple may refuse lossless licenses."
    )
    return True


def warn_content_restrictions(api: AppleMusicApi, output: Console) -> None:
    """Report restrictions returned by the account endpoint, not missing data."""
    restrictions = getattr(api, "account_restrictions", None)
    if isinstance(restrictions, dict) and restrictions:
        output.print(
            "[yellow]![/yellow] Your Apple Music account has content restrictions "
            "enabled; some content may not be downloadable"
        )


async def warn_high_resolution_security(
    drm: Drm,
    output: Console,
    *,
    max_height: int,
) -> None:
    """Warn about a verified insufficient device security level above 1080p."""
    if max_height <= 1080 or not isinstance(drm, Drm):
        return
    level = await drm.get_device_security_level()
    if level is None:
        return
    if drm.backend == DrmBackend.WIDEVINE:
        if level == 1:
            return
        description = f"Widevine L{level}"
    elif drm.backend == DrmBackend.PLAYREADY:
        if level >= 3000:
            return
        description = f"PlayReady SL{level}"
    else:
        return
    output.print(
        f"[yellow]![/yellow] Requested video height up to {max_height}p, "
        f"but the DRM device reports {description}. Video above 1080p "
        "requires Widevine L1 or PlayReady SL3000; higher-resolution "
        "downloads may fail"
    )
