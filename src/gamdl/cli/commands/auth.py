"""Explicitly configure or change the Apple Music authentication method."""

import asyncio
from contextlib import AsyncExitStack
from types import SimpleNamespace

import click

from gamdl.api import AppleStoreError, GamdlApiError

from ..config.loader import ConfigError
from ..output import console
from ..session import authenticate, save_auth_options


@click.command("auth")
@click.option(
    "--apple-auth-state-dir",
    type=click.Path(file_okay=False),
    help="Validate this Apple Account device and save it as the authentication method",
)
@click.option(
    "--sign-in-again",
    is_flag=True,
    help="Sign in to Apple Account again, even with a saved session",
)
@click.pass_context
def auth(
    ctx: click.Context, apple_auth_state_dir: str | None, sign_in_again: bool
) -> None:
    """Choose, validate, and save an Apple Music authentication method."""
    root = ctx.find_root().obj
    if root["no_config"]:
        raise click.ClickException("'gamdl auth' requires YAML configuration")
    config = root["settings"].auth
    apple_account = apple_auth_state_dir is not None or sign_in_again
    options = SimpleNamespace(
        **vars(config),
        auth_mode="apple-auth" if apple_account else config.mode,
        sign_in_again=sign_in_again,
    )
    if apple_auth_state_dir is not None:
        options.apple_auth_state_dir = apple_auth_state_dir

    async def run() -> None:
        async with AsyncExitStack() as stack:
            await authenticate(
                options, stack, console=console(), force_setup=not apple_account
            )
            if apple_account:
                save_auth_options(root["config_path"], options)
                click.echo("Apple Account authenticated; settings saved.")

    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        raise click.Abort() from None
    except AppleStoreError as error:
        raise click.ClickException(str(error)) from None
    except ConfigError:
        raise click.ClickException(
            "Unable to save Apple Account authentication settings."
        ) from None
    except GamdlApiError:
        raise click.ClickException(
            "Apple Music authentication could not be validated; settings were not saved"
        ) from None
