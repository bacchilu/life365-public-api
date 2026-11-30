"""Send an authenticated Salesforce POST with one retry after HTTP 401."""

import httpx

from app.application.exceptions import (
    SalesforceRequestException,
    SalesforceTimeoutException,
)

from .auth import SalesforceSession, get_session, invalidate_session
from .payload import JsonValue
from .settings import (
    SalesforceConnectionSettings,
    SalesforceEndpoint,
    SalesforceSettings,
)


async def post_to_salesforce(
    client: httpx.AsyncClient,
    settings: SalesforceConnectionSettings,
    endpoint: SalesforceEndpoint,
    payload: dict[str, JsonValue],
) -> httpx.Response:
    async def post(session: SalesforceSession) -> httpx.Response:
        url = _endpoint_url(settings, endpoint, session)
        try:
            return await client.post(
                url,
                json=payload,
                headers={"Authorization": f"Bearer {session.access_token}"},
                timeout=settings.timeout_seconds,
                follow_redirects=False,
            )
        except httpx.TimeoutException:
            raise SalesforceTimeoutException(
                "Salesforce delivery timed out; the remote outcome is unknown and the request was not retried"
            ) from None
        except httpx.RequestError:
            raise SalesforceRequestException(
                "Salesforce delivery failed; the remote outcome may be unknown and the request was not retried"
            ) from None

    session = await get_session(client, settings)
    response = await post(session)
    if response.status_code == 401:
        invalidate_session(settings, session)
        session = await get_session(client, settings)
        response = await post(session)
        if response.status_code == 401:
            invalidate_session(settings, session)
    return response


def _endpoint_url(
    settings: SalesforceConnectionSettings,
    endpoint: SalesforceEndpoint,
    session: SalesforceSession,
) -> str:
    if isinstance(settings, SalesforceSettings):
        match endpoint:
            case SalesforceEndpoint.CUSTOMER:
                return settings.customer_url
            case SalesforceEndpoint.PRODUCT:
                return settings.product_sync_url
            case SalesforceEndpoint.ORDER:
                return settings.order_sync_url
            case SalesforceEndpoint.MARKETING:
                return settings.marketing_products_url
    if session.instance_url is None:
        raise SalesforceRequestException(
            "Salesforce production instance URL is missing"
        )
    return session.instance_url + endpoint
