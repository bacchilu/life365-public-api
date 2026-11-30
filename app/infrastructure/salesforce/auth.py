"""Exchange Salesforce OAuth credentials and cache sessions per configuration."""

import asyncio
from dataclasses import dataclass, field

import httpx

from app.application.exceptions import (
    SalesforceRequestException,
    SalesforceTimeoutException,
)

from .settings import SalesforceConnectionSettings, SalesforceProductionSettings


@dataclass(frozen=True, slots=True)
class SalesforceSession:
    access_token: str = field(repr=False)
    instance_url: str | None = None


_sessions: dict[SalesforceConnectionSettings, SalesforceSession] = {}
_token_lock = asyncio.Lock()


async def get_session(
    client: httpx.AsyncClient, settings: SalesforceConnectionSettings
) -> SalesforceSession:
    async with _token_lock:
        session = _sessions.get(settings)
        if session is not None:
            return session
        try:
            response = await client.post(
                settings.token_url,
                data=_grant_data(settings),
                timeout=settings.timeout_seconds,
                follow_redirects=False,
            )
        except httpx.TimeoutException:
            raise SalesforceTimeoutException(
                "Salesforce authentication timed out; no event was sent"
            ) from None
        except httpx.RequestError:
            raise SalesforceRequestException(
                "Salesforce authentication is unavailable; no event was sent"
            ) from None
        if response.status_code != 200:
            raise SalesforceRequestException(
                f"Salesforce authentication failed (HTTP {response.status_code}); no event was sent",
                remote_status=response.status_code,
            )
        try:
            payload = response.json()
        except ValueError:
            raise SalesforceRequestException(
                "Salesforce returned an invalid authentication response"
            ) from None
        token = payload.get("access_token") if isinstance(payload, dict) else None
        if not isinstance(token, str) or not token.strip():
            raise SalesforceRequestException("Salesforce returned no access token")
        instance_url = None
        if isinstance(settings, SalesforceProductionSettings):
            received = payload.get("instance_url")
            try:
                if not isinstance(received, str):
                    raise TypeError
                instance_url = settings.validate_instance_url(received)
            except (TypeError, ValueError):
                raise SalesforceRequestException(
                    "Salesforce returned an invalid production instance URL; no event was sent"
                ) from None
        session = SalesforceSession(token, instance_url)
        _sessions[settings] = session
        return session


def invalidate_session(
    settings: SalesforceConnectionSettings, used_session: SalesforceSession
) -> None:
    if _sessions.get(settings) is used_session:
        del _sessions[settings]


def _grant_data(settings: SalesforceConnectionSettings) -> dict[str, str]:
    if isinstance(settings, SalesforceProductionSettings):
        return {
            "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
            "assertion": settings.jwt_assertion,
        }
    return {
        "grant_type": "client_credentials",
        "client_id": settings.client_id,
        "client_secret": settings.client_secret,
    }
