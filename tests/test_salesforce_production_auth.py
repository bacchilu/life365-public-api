"""Verify JWT Bearer delivery and destination isolation without external HTTP."""

import asyncio
import json
from dataclasses import replace
from urllib.parse import parse_qs

import httpx
import pytest

from app.application.dtos.customer_reactivation import CustomerReactivationRequest
from app.application.dtos.order_cross_sell import OrderCrossSellRequest
from app.application.exceptions import (
    SalesforceConfigurationException,
    SalesforceRequestException,
)
from app.infrastructure.salesforce import (
    SalesforceCustomerAPI,
    SalesforceOrderAPI,
    SalesforceProductAPI,
    SalesforceProductionSettings,
    SalesforceSettings,
    auth,
    settings,
)
from app.infrastructure.salesforce.marketing_client import SalesforceMarketingAPI
from app.infrastructure.salesforce.settings import SalesforceEndpoint
from app.infrastructure.salesforce.transport import post_to_salesforce
from tests.test_salesforce_customer_api import _event as customer_event
from tests.test_salesforce_order_api import event as order_event
from tests.test_salesforce_product_api import _event as product_event

_PRODUCTION = SalesforceProductionSettings(
    token_url="https://login.salesforce.com/services/oauth2/token",
    instance_url="https://prod.my.salesforce.com",
    jwt_assertion="synthetic-production-assertion",
)
_UAT = SalesforceSettings(
    "https://uat.sandbox.my.salesforce.com/services/oauth2/token",
    "https://uat.sandbox.my.salesforce.com/custom-customer-url",
    "uat-client",
    "uat-secret",
)
_TOKEN = "synthetic-production-access-token"


@pytest.fixture(autouse=True)
def empty_sessions(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(auth, "_sessions", {})
    monkeypatch.setattr(auth, "_token_lock", asyncio.Lock())


def _authentication_reply(
    token: str = _TOKEN, instance_url: str = _PRODUCTION.instance_url
) -> httpx.Response:
    return httpx.Response(
        200, json={"access_token": token, "instance_url": instance_url}
    )


@pytest.mark.anyio
async def test_all_adapters_use_the_authenticated_org_and_share_the_jwt_session() -> (
    None
):
    deliveries: list[str] = []
    login = 0

    def handle(request: httpx.Request) -> httpx.Response:
        nonlocal login
        assert request.method == "POST"
        if str(request.url) == _PRODUCTION.token_url:
            login += 1
            assert (
                request.headers["content-type"] == "application/x-www-form-urlencoded"
            )
            assert "authorization" not in request.headers
            assert parse_qs(request.content.decode()) == {
                "grant_type": ["urn:ietf:params:oauth:grant-type:jwt-bearer"],
                "assertion": [_PRODUCTION.jwt_assertion],
            }
            return _authentication_reply(instance_url=_PRODUCTION.instance_url + "/")

        assert request.url.host == "prod.my.salesforce.com"
        assert request.headers["authorization"] == f"Bearer {_TOKEN}"
        assert _PRODUCTION.jwt_assertion.encode() not in request.content
        deliveries.append(request.url.path)
        data = json.loads(request.content)
        if request.url.path == "/services/apexrest/marketing/products/":
            cross_sell = "order_id" in data
            count = 3 if cross_sell else 4
            return httpx.Response(
                201,
                json={
                    "success": True,
                    "flow": "recommended_products"
                    if cross_sell
                    else "cross_sell_products",
                    "recordsCreated": count,
                    "recordIds": [str(index) for index in range(count)],
                },
            )

        return httpx.Response(
            201,
            json={
                "success": True,
                "eventId": data["eventId"],
                "referenceId": data["referenceId"],
                "accountId": "test-account",
                "recordId": "test-record",
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        await SalesforceCustomerAPI(_PRODUCTION, client).send_customer(customer_event())
        await SalesforceProductAPI(_PRODUCTION, client).send_product(product_event())
        await SalesforceOrderAPI(_PRODUCTION, client).send_order(order_event())
        marketing = SalesforceMarketingAPI(_PRODUCTION, client)
        await marketing.send_order_cross_sell(OrderCrossSellRequest(12, 4, (1, 2, 3)))
        await marketing.send_customer_reactivation(
            CustomerReactivationRequest(4, (1, 2, 3, 4), ())
        )

    assert login == 1
    assert deliveries == [
        "/services/apexrest/customer/sync/",
        "/services/apexrest/product/sync/",
        "/services/apexrest/order/sync/",
        "/services/apexrest/marketing/products/",
        "/services/apexrest/marketing/products/",
    ]
    assert _PRODUCTION.jwt_assertion not in repr(_PRODUCTION)
    assert _TOKEN not in repr(auth._sessions)


@pytest.mark.anyio
@pytest.mark.parametrize(
    "instance_url",
    [
        None,
        "https://attacker.invalid",
        "http://prod.my.salesforce.com",
        "https://uat.sandbox.my.salesforce.com",
        "https://prod.my.salesforce.com:444",
        "https://user:pass@prod.my.salesforce.com",
        "https://prod.my.salesforce.com/other",
        "https://prod.my.salesforce.com?query=value",
    ],
)
async def test_rejects_an_untrusted_instance_without_a_delivery(
    instance_url: str | None,
) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == _PRODUCTION.token_url
        return httpx.Response(
            200, json={"access_token": _TOKEN, "instance_url": instance_url}
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        with pytest.raises(
            SalesforceRequestException, match="invalid production instance URL"
        ):
            await post_to_salesforce(client, _PRODUCTION, SalesforceEndpoint.ORDER, {})
    assert not auth._sessions


@pytest.mark.anyio
async def test_production_refresh_keeps_the_sandbox_session_and_repeats_only_once() -> (
    None
):
    traffic: list[httpx.Request] = []
    production_logins = 0

    def handle(request: httpx.Request) -> httpx.Response:
        nonlocal production_logins
        traffic.append(request)
        if str(request.url) == _UAT.token_url:
            assert parse_qs(request.content.decode())["grant_type"] == [
                "client_credentials"
            ]
            return httpx.Response(200, json={"access_token": "synthetic-uat-token"})
        if str(request.url) == _PRODUCTION.token_url:
            production_logins += 1
            return _authentication_reply(token=f"production-{production_logins}")
        if str(request.url) == _UAT.customer_url:
            assert request.headers["authorization"] == "Bearer synthetic-uat-token"
            return httpx.Response(201)
        assert (
            str(request.url) == _PRODUCTION.instance_url + SalesforceEndpoint.CUSTOMER
        )
        assert (
            request.headers["authorization"] == f"Bearer production-{production_logins}"
        )
        return httpx.Response(401)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        await post_to_salesforce(client, _UAT, SalesforceEndpoint.CUSTOMER, {})
        response = await post_to_salesforce(
            client, _PRODUCTION, SalesforceEndpoint.CUSTOMER, {"referenceId": 1}
        )
        await post_to_salesforce(client, _UAT, SalesforceEndpoint.CUSTOMER, {})

    assert response.status_code == 401
    assert len(traffic) == 7
    assert production_logins == 2
    assert traffic[3].content == traffic[5].content
    assert set(auth._sessions) == {_UAT}


@pytest.mark.anyio
async def test_jwt_rejection_does_not_send_or_echo_credentials() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == _PRODUCTION.token_url
        return httpx.Response(
            400, json={"error_description": _PRODUCTION.jwt_assertion}
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        with pytest.raises(SalesforceRequestException, match="HTTP 400") as error:
            await post_to_salesforce(
                client, _PRODUCTION, SalesforceEndpoint.MARKETING, {}
            )
    assert _PRODUCTION.jwt_assertion not in str(error.value)
    assert not auth._sessions


def test_production_settings_are_opt_in_without_a_sandbox_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    values = {
        "SALESFORCE_SANDBOX_TOKEN_URL": _UAT.token_url,
        "SALESFORCE_SANDBOX_CLIENT_ID": _UAT.client_id,
        "SALESFORCE_SANDBOX_CLIENT_SECRET": _UAT.client_secret,
    }
    monkeypatch.setattr(settings, "_environment", lambda: values)
    with pytest.raises(SalesforceConfigurationException):
        SalesforceProductionSettings.load()

    values.update(
        SALESFORCE_PRODUCTION_TOKEN_URL=_PRODUCTION.token_url,
        SALESFORCE_PRODUCTION_INSTANCE_URL=_PRODUCTION.instance_url,
        SALESFORCE_PRODUCTION_JWT_ASSERTION=_PRODUCTION.jwt_assertion,
    )
    assert SalesforceProductionSettings.load() == _PRODUCTION
    assert SalesforceSettings.load().token_url == _UAT.token_url


def test_production_configuration_requires_https_and_a_nonempty_assertion() -> None:
    with pytest.raises(SalesforceConfigurationException):
        replace(
            _PRODUCTION, token_url="http://login.salesforce.com/services/oauth2/token"
        )
    with pytest.raises(SalesforceConfigurationException):
        replace(_PRODUCTION, jwt_assertion="")
