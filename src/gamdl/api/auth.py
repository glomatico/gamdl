"""Shared credential callbacks, Wrapper credentials and legacy auth imports."""

from __future__ import annotations

import inspect
from collections.abc import Awaitable, Callable
from typing import TypeVar

from .apple_music.credentials import AppleMusicCredentials
from .apple_music.web.auth import fetch_developer_token, media_user_token_from_cookies
from .exceptions import GamdlAuthenticationError

__all__ = [
    "AppleMusicCredentials",
    "CredentialsPrompt",
    "TwoFactorPrompt",
    "credentials_from_wrapper",
    "fetch_developer_token",
    "invoke_prompt",
    "media_user_token_from_cookies",
]

T = TypeVar("T")

CredentialsPrompt = Callable[[], tuple[str, str] | Awaitable[tuple[str, str]]]
TwoFactorPrompt = Callable[[], str | Awaitable[str]]


def credentials_from_wrapper(account: dict) -> AppleMusicCredentials:
    """Extract Apple Music tokens from a trusted local Wrapper response.

    Raises:
        GamdlAuthenticationError: Wrapper authentication data is incomplete.
    """
    if not isinstance(account, dict):
        raise GamdlAuthenticationError("Wrapper did not provide valid authentication")
    developer_token = account.get("dev_token")
    media_user_token = account.get("music_user_token")
    if (
        not isinstance(developer_token, str)
        or not developer_token
        or not isinstance(media_user_token, str)
        or not media_user_token
    ):
        raise GamdlAuthenticationError("Wrapper authentication tokens are missing")
    return AppleMusicCredentials(developer_token, media_user_token)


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
