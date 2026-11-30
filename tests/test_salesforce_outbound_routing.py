"""Exercise both API compositions to the HTTP boundary without remote writes."""

import asyncio
import json
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from functools import partial
from typing import Literal
from urllib.parse import parse_qs

import httpx
import pytest

from app.api.application import create_api_application
from app.api.dependencies import get_auth_service
from app.api.integrations import (
    customer_reactivation_dependencies,
    export_dependencies,
    order_cross_sell_dependencies,
    order_export_dependencies,
    product_export_dependencies,
)
from app.api.sandbox import create_sandbox_application
from app.api.sandbox.settings import SandboxSettings
from app.application.dtos.customer_integration import IntegrationCustomerData
from app.application.dtos.order_cross_sell import OrderCrossSellState
from app.application.dtos.order_integration import IntegrationOrderData
from app.application.dtos.product_integration import IntegrationProductData
from app.infrastructure.data_mapper.customer_export import (
    PostgreSQLCustomerExportDataMapper,
)
from app.infrastructure.data_mapper.customer_reactivation import (
    PostgreSQLCustomerReactivationDataMapper,
)
from app.infrastructure.data_mapper.order_cross_sell import (
    PostgreSQLOrderCrossSellDataMapper,
)
from app.infrastructure.data_mapper.order_export import PostgreSQLOrderExportDataMapper
from app.infrastructure.data_mapper.product_export import (
    PostgreSQLProductExportDataMapper,
)
from app.infrastructure.salesforce import auth, settings
from app.infrastructure.salesforce.settings import SalesforceEndpoint
from tests.test_customer_export_service import customer_data
from tests.test_order_export_service import order_data
from tests.test_product_export_api import Auth
from tests.test_product_export_service import product_data

_PRODUCTION = "production.example"
_UAT = "uat.example"
_TOKEN_PATH = "/services/oauth2/token"


@dataclass(frozen=True, slots=True)
class Operation:
    method: Literal["POST", "PUT", "DELETE"]
    path: str
    endpoint: SalesforceEndpoint
    body: dict[str, list[str]] | None = None


_OPERATIONS = [
    Operation("POST", "/customers/42", SalesforceEndpoint.CUSTOMER),
    Operation("PUT", "/customers/42", SalesforceEndpoint.CUSTOMER),
    Operation("POST", "/products/101", SalesforceEndpoint.PRODUCT),
    Operation("PUT", "/products/101", SalesforceEndpoint.PRODUCT),
    Operation("DELETE", "/products/101", SalesforceEndpoint.PRODUCT),
    Operation("POST", "/orders/1001", SalesforceEndpoint.ORDER),
    Operation("PUT", "/orders/1001", SalesforceEndpoint.ORDER),
    Operation("DELETE", "/orders/1001", SalesforceEndpoint.ORDER),
    Operation(
        "POST",
        "/orders/1001/marketing/cross-sell",
        SalesforceEndpoint.MARKETING,
        {"related_product": ["101", "102", "103"]},
    ),
    Operation(
        "POST",
        "/customers/42/marketing/reactivation",
        SalesforceEndpoint.MARKETING,
        {"related_product": ["101", "102", "103", "104"], "related_product2": []},
    ),
]


@dataclass
class Scenario:
    config: dict[str, str | None] = field(
        default_factory=lambda: {
            "SALESFORCE_PRODUCTION_TOKEN_URL": f"https://{_PRODUCTION}{_TOKEN_PATH}",
            "SALESFORCE_PRODUCTION_INSTANCE_URL": f"https://{_PRODUCTION}",
            "SALESFORCE_PRODUCTION_JWT_ASSERTION": "production-assertion",
            "SALESFORCE_SANDBOX_TOKEN_URL": f"https://{_UAT}{_TOKEN_PATH}",
            "SALESFORCE_SANDBOX_CLIENT_ID": "uat-id",
            "SALESFORCE_SANDBOX_CLIENT_SECRET": "uat-secret",
        }
    )
    auth_rejected_host: str | None = None
    requests: list[httpx.Request] = field(default_factory=list)
    reads: list[tuple[str, int]] = field(default_factory=list)

    def respond(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        host = request.url.host
        assert host in {_PRODUCTION, _UAT}
        assert request.method == "POST"
        if request.url.path == _TOKEN_PATH:
            expected_form = (
                {
                    "grant_type": ["urn:ietf:params:oauth:grant-type:jwt-bearer"],
                    "assertion": ["production-assertion"],
                }
                if host == _PRODUCTION
                else {
                    "grant_type": ["client_credentials"],
                    "client_id": ["uat-id"],
                    "client_secret": ["uat-secret"],
                }
            )
            assert parse_qs(request.content.decode()) == expected_form
            if self.auth_rejected_host == host:
                return httpx.Response(400, json={"error": "invalid_grant"})
            return httpx.Response(
                200,
                json={
                    "access_token": f"token-for-{host}",
                    "instance_url": f"https://{host}",
                },
            )
        assert request.headers["Authorization"] == f"Bearer token-for-{host}"
        data = json.loads(request.content)
        if request.url.path == SalesforceEndpoint.MARKETING:
            is_reactivation = "related_product2" in data
            count = len(data["related_product"]) + len(data.get("related_product2", []))
            return httpx.Response(
                201,
                json={
                    "success": True,
                    "flow": "cross_sell_products"
                    if is_reactivation
                    else "recommended_products",
                    "recordsCreated": count,
                    "recordIds": [f"test-record-{i}" for i in range(count)],
                },
            )
        return httpx.Response(
            200,
            json={
                "success": True,
                "eventId": data["eventId"],
                "referenceId": data["referenceId"],
                "accountId": "test-account",
                "recordId": "test-record",
            },
        )


@pytest.fixture
async def scenario(
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[tuple[httpx.AsyncClient, Scenario]]:
    case = Scenario()

    async def read_customer(
        self: PostgreSQLCustomerExportDataMapper, identifier: int
    ) -> IntegrationCustomerData:
        case.reads.append((self._connection_string, identifier))
        return customer_data()

    async def read_product(
        self: PostgreSQLProductExportDataMapper, identifier: int
    ) -> IntegrationProductData:
        case.reads.append((self._connection_string, identifier))
        return product_data()

    async def product_exists(
        self: PostgreSQLProductExportDataMapper, identifier: int
    ) -> bool:
        case.reads.append((self._connection_string, identifier))
        return True

    async def read_order(
        self: PostgreSQLOrderExportDataMapper, identifier: int
    ) -> IntegrationOrderData:
        case.reads.append((self._connection_string, identifier))
        return order_data()

    async def order_exists(
        self: PostgreSQLOrderExportDataMapper, identifier: int
    ) -> bool:
        case.reads.append((self._connection_string, identifier))
        return True

    async def cross_sell(
        self: PostgreSQLOrderCrossSellDataMapper, identifier: int
    ) -> OrderCrossSellState:
        case.reads.append((self._connection_string, identifier))
        return OrderCrossSellState(42, "ACCEPTED", 25)

    async def is_inactive(
        self: PostgreSQLCustomerReactivationDataMapper, identifier: int
    ) -> bool:
        case.reads.append((self._connection_string, identifier))
        return True

    monkeypatch.setattr(
        PostgreSQLCustomerExportDataMapper, "get_customer", read_customer
    )
    monkeypatch.setattr(PostgreSQLProductExportDataMapper, "get_product", read_product)
    monkeypatch.setattr(
        PostgreSQLProductExportDataMapper, "product_exists", product_exists
    )
    monkeypatch.setattr(PostgreSQLOrderExportDataMapper, "get_order", read_order)
    monkeypatch.setattr(PostgreSQLOrderExportDataMapper, "order_exists", order_exists)
    monkeypatch.setattr(
        PostgreSQLOrderCrossSellDataMapper, "get_cross_sell_state", cross_sell
    )
    monkeypatch.setattr(
        PostgreSQLCustomerReactivationDataMapper, "is_inactive", is_inactive
    )
    for composition in (
        export_dependencies,
        product_export_dependencies,
        order_export_dependencies,
        order_cross_sell_dependencies,
        customer_reactivation_dependencies,
    ):
        monkeypatch.setattr(composition, "DATABASE_URL", "production-db")
    monkeypatch.setattr(export_dependencies, "_salesforce_gateway", None)
    monkeypatch.setattr(
        product_export_dependencies, "_salesforce_product_gateway", None
    )
    monkeypatch.setattr(order_export_dependencies, "_salesforce_order_gateway", None)
    monkeypatch.setattr(settings, "_environment", lambda: case.config)
    monkeypatch.setattr(auth, "_sessions", {})
    monkeypatch.setattr(auth, "_token_lock", asyncio.Lock())

    production = create_api_application("Production")
    sandbox = create_sandbox_application(
        SandboxSettings("sandbox-db", "sandbox-jwt", b"sandbox-fingerprint")
    )
    production.mount("/sandbox", sandbox)
    production.dependency_overrides[get_auth_service] = lambda: Auth("production-token")
    sandbox.dependency_overrides[get_auth_service] = lambda: Auth("sandbox-token")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=production, root_path="/public-api"),
        base_url="http://test",
    ) as client:
        monkeypatch.setattr(
            httpx,
            "AsyncClient",
            partial(httpx.AsyncClient, transport=httpx.MockTransport(case.respond)),
        )
        yield client, case


async def _call(
    client: httpx.AsyncClient,
    operation: Operation,
    *,
    sandbox: bool,
) -> httpx.Response:
    prefix = "/sandbox" if sandbox else ""
    token = "sandbox-token" if sandbox else "production-token"
    return await client.request(
        operation.method,
        f"/public-api{prefix}/integrations/salesforce{operation.path}",
        headers={"Authorization": f"Bearer {token}"},
        json=operation.body,
    )


@pytest.mark.anyio
@pytest.mark.parametrize("operation", _OPERATIONS)
async def test_routes_select_separate_databases_orgs_and_tokens(
    scenario: tuple[httpx.AsyncClient, Scenario],
    operation: Operation,
) -> None:
    client, case = scenario
    for sandbox in (False, True, False):
        response = await _call(client, operation, sandbox=sandbox)
        assert response.status_code == (201 if operation.method == "POST" else 200)
        assert response.json()["success"] is True
    identifier = int(operation.path.split("/")[2])
    assert case.reads == [
        ("production-db", identifier),
        ("sandbox-db", identifier),
        ("production-db", identifier),
    ]
    assert [(request.url.host, request.url.path) for request in case.requests] == [
        (_PRODUCTION, _TOKEN_PATH),
        (_PRODUCTION, operation.endpoint),
        (_UAT, _TOKEN_PATH),
        (_UAT, operation.endpoint),
        (_PRODUCTION, operation.endpoint),
    ]


@pytest.mark.anyio
@pytest.mark.parametrize("operation", _OPERATIONS)
@pytest.mark.parametrize("sandbox", [False, True])
@pytest.mark.parametrize("failure", ["configuration", "oauth"])
async def test_unavailable_destination_does_not_fall_back(
    scenario: tuple[httpx.AsyncClient, Scenario],
    operation: Operation,
    sandbox: bool,
    failure: str,
) -> None:
    client, case = scenario
    if failure == "configuration":
        variable = (
            "SALESFORCE_SANDBOX_CLIENT_SECRET"
            if sandbox
            else "SALESFORCE_PRODUCTION_JWT_ASSERTION"
        )
        del case.config[variable]
    else:
        case.auth_rejected_host = _UAT if sandbox else _PRODUCTION

    response = await _call(client, operation, sandbox=sandbox)
    assert response.status_code == (503 if failure == "configuration" else 502)
    assert [(request.url.host, request.url.path) for request in case.requests] == (
        [(case.auth_rejected_host, _TOKEN_PATH)] if failure == "oauth" else []
    )
