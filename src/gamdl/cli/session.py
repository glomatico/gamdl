"""Apple Account sign-in and DRM session startup."""

from contextlib import AsyncExitStack
from pathlib import Path

from rich.console import Console

from gamdl.api import AppleMusicApi
from gamdl.drm import Drm

from .config.loader import save_auth_configuration
from .prompts import ask_text


async def authenticate(options, stack: AsyncExitStack, *, console: Console):
    """Restore the SDK session, prompting only when Apple requires sign-in."""
    status = console.status("Authenticating...", spinner="dots")

    async def prompt(label: str, *, password: bool = False):
        status.stop()
        try:
            return await ask_text(f"{label}:", password=password)
        finally:
            status.start()

    async def credentials():
        return await prompt("Apple Account email"), await prompt(
            "Password", password=True
        )

    async def two_factor():
        return await prompt("Two-factor authentication code", password=True)

    with status:
        api = await stack.enter_async_context(
            await AppleMusicApi.from_apple_auth(
                options.apple_auth_state_dir,
                get_credentials=credentials,
                get_2fa_code=two_factor,
                sign_in_again=getattr(options, "sign_in_again", False),
                storefront=options.storefront,
                language=options.language,
            )
        )
    return api


def save_auth_options(path: Path, options) -> None:
    save_auth_configuration(path, apple_auth_state_dir=options.apple_auth_state_dir)


async def create_drm(options, api):
    return Drm.from_account(
        api,
        drm_fallback=options.drm_fallback,
        disable_kotone=options.disable_kotone,
        widevine_device_path=options.widevine_device_path,
        playready_device_path=options.playready_device_path,
    )
