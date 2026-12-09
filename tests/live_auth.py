"""Saved Apple Account sessions for explicitly requested live tests."""

from __future__ import annotations

import os
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import AsyncIterator

from dotenv import load_dotenv

from gamdl.api import AppleMusicApi, RequestPacer

ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True, repr=False)
class LiveSettings:
    storefront: str = "br"
    apple_auth_path: str | None = None

    def __repr__(self) -> str:
        return "LiveSettings(<redacted>)"

    @classmethod
    def from_env(cls) -> LiveSettings:
        load_dotenv(ROOT / ".env", override=False)
        return cls(
            storefront=os.getenv("GAMDL_APPLE_STOREFRONT", "br"),
            apple_auth_path=os.getenv("GAMDL_APPLE_AUTH_PATH")
            or os.getenv("GAMDL_APPLE_AUTH_STATE_DIR")
            or None,
        )


@dataclass(repr=False)
class LiveSession:
    api: AppleMusicApi
    source: str = "apple-auth"

    def __repr__(self) -> str:
        return "LiveSession(source='apple-auth', api=<redacted>)"


@asynccontextmanager
async def open_live_session(
    settings: LiveSettings, *, interval: float = 0.25
) -> AsyncIterator[LiveSession]:
    """Restore the SDK device without credential prompts or alternate accounts."""
    async with await AppleMusicApi.from_apple_auth(
        settings.apple_auth_path,
        storefront=settings.storefront,
        pacer=RequestPacer(interval=interval),
    ) as api:
        yield LiveSession(api)
