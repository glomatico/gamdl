"""Sign in, validate saved sessions or remove local account credentials."""

import asyncio
from contextlib import AsyncExitStack
from types import SimpleNamespace

import click

from gamdl.api import AppleMusicApi, AppleStoreError, GamdlApiError

from ..config.loader import ConfigError
from ..output import console
from ..session import authenticate, save_auth_options


@click.command("auth")
@click.option(
    "--apple-auth-path",
    "--apple-auth-state-dir",
    type=click.Path(),
    help="Apple Account file (default: ~/.gamdl/apple-auth.json); old directories migrate",
)
@click.option(
    "--sign-in-again",
    is_flag=True,
    help="Sign in to Apple Account again, even with a saved session",
)
@click.option(
    "--logout",
    is_flag=True,
    help="Remove local sessions and cookies, retaining device identity (no server revocation)",
)
@click.pass_context
def auth(
    ctx: click.Context, apple_auth_path: str | None, sign_in_again: bool, logout: bool
) -> None:
    """Sign in to Apple Account, or log out locally with --logout."""
    root = ctx.find_root().obj
    if logout and sign_in_again:
        raise click.UsageError("--logout and --sign-in-again are mutually exclusive")
    if root["no_config"] and not logout:
        raise click.ClickException("'gamdl auth' requires YAML configuration")
    config = root["settings"].auth
    options = SimpleNamespace(
        **vars(config),
        sign_in_again=sign_in_again,
    )
    if apple_auth_path is not None:
        options.apple_auth_path = apple_auth_path

    async def run() -> None:
        if logout:
            changed = await AppleMusicApi.logout_apple_auth(options.apple_auth_path)
            click.echo(
                "Local Apple Account session removed. Device identity retained."
                if changed
                else "No saved Apple Account session to remove."
            )
            return
        async with AsyncExitStack() as stack:
            await authenticate(options, stack, console=console())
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
