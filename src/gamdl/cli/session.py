"""Apple Account sign-in and DRM session startup."""

from contextlib import AsyncExitStack
from pathlib import Path

import click
from rich.console import Console

from gamdl.api import AppleMusicApi
from gamdl.drm import Drm

from .config.loader import save_auth_configuration
from .prompts import ask_file, ask_text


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
    if options.drm_backend == "auto":
        return Drm.from_account(api, device_path=options.device_path)
    if options.drm_backend == "fairplay":
        if api.supports_store_playback is not True:
            raise click.ClickException(
                "FairPlay requires Apple Account authentication."
            )
        return Drm.from_fairplay(api)
    device_path = options.device_path
    if options.drm_backend == "playready":
        device_path = str(
            await ask_file(device_path, label="PlayReady .prd", extension=".prd")
        )
        return Drm.from_playready(api, device_path=device_path)
    if device_path:
        device_path = str(await ask_file(device_path, label="Widevine device"))
    return Drm.from_widevine(api, device_path=device_path)
