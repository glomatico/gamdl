"""AMP account validation and subscription metadata for every sign-in method."""

from __future__ import annotations

from typing import Any

from gamdl.transport import ApiHttpClient

from ...constants import APPLE_MUSIC_ACCOUNT_URL
from ...exceptions import GamdlAuthenticationError
from ..credentials import AppleMusicCredentials


async def get_account_info(
    http: ApiHttpClient, credentials: AppleMusicCredentials
) -> dict[str, Any]:
    account = await http.request_json(
        "GET",
        APPLE_MUSIC_ACCOUNT_URL,
        operation="get_account_info",
        params={"meta": "subscription"},
        headers=credentials.headers,
    )
    if account.get("errors"):
        raise GamdlAuthenticationError("Apple Music account validation failed")
    return account


class AccountEndpoints:
    """Read the account metadata validated when the API was opened."""

    @property
    def active_subscription(self) -> bool:
        """Whether account metadata confirms an active Apple Music subscription.

        Returns ``False`` if the API instance has no authenticated account
        information, which is not proof that the account lacks a subscription.
        """
        return bool(
            (self.account_info or {})
            .get("meta", {})
            .get("subscription", {})
            .get("active")
        )

    @property
    def account_restrictions(self) -> dict[str, Any] | None:
        """Return account content restrictions, if present in account metadata."""
        data = (self.account_info or {}).get("data") or []
        return data[0].get("attributes", {}).get("restrictions") if data else None
