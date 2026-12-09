"""Shared Apple Account credential callbacks."""

from __future__ import annotations

import inspect
from collections.abc import Awaitable, Callable
from typing import TypeVar

from .apple_music.credentials import AppleMusicCredentials
from .apple_music.web.auth import fetch_developer_token

__all__ = [
    "AppleMusicCredentials",
    "CredentialsPrompt",
    "TwoFactorPrompt",
    "fetch_developer_token",
    "invoke_prompt",
]

T = TypeVar("T")

CredentialsPrompt = Callable[[], tuple[str, str] | Awaitable[tuple[str, str]]]
TwoFactorPrompt = Callable[[], str | Awaitable[str]]


async def invoke_prompt(
    callback: Callable[[], T | Awaitable[T]],
) -> T:
    """Run a host-supplied credential/2FA callback and await it if necessary.

    This helper is UI-agnostic: the callback may use a CLI prompt, a bot, or
    an external authentication interface. It does not create prompts itself.
    """
    result = callback()
    if inspect.isawaitable(result):
        return await result
    return result
