"""Send recommendations to the Salesforce Marketing endpoint."""

from collections.abc import Callable

import httpx

from app.application.dtos.customer_reactivation import (
    CustomerReactivationReceipt,
    CustomerReactivationRequest,
)
from app.application.dtos.order_cross_sell import (
    OrderCrossSellReceipt,
    OrderCrossSellRequest,
)
from app.application.exceptions import SalesforceRequestException
from app.application.ports import (
    SalesforceCustomerReactivationGateway,
    SalesforceMarketingGateway,
)

from .payload import JsonValue
from .settings import (
    SalesforceConnectionSettings,
    SalesforceEndpoint,
)
from .transport import post_to_salesforce


class SalesforceMarketingAPI(
    SalesforceMarketingGateway, SalesforceCustomerReactivationGateway
):
    def __init__(
        self,
        settings: SalesforceConnectionSettings
        | Callable[[], SalesforceConnectionSettings],
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._settings = settings
        self._http_client = http_client

    async def send_order_cross_sell(
        self, request: OrderCrossSellRequest
    ) -> OrderCrossSellReceipt:
        payload: dict[str, JsonValue] = {
            "customer_id": str(request.customer_id),
            "order_id": request.order_id,
            "related_product": [str(product_id) for product_id in request.product_ids],
        }
        response = await self._submit(payload)
        return OrderCrossSellReceipt(
            _parse_receipt(
                response,
                expected_flow="recommended_products",
                expected_count=len(request.product_ids),
                operation="cross-selling",
            )
        )

    async def send_customer_reactivation(
        self, request: CustomerReactivationRequest
    ) -> CustomerReactivationReceipt:
        payload: dict[str, JsonValue] = {
            "customer_id": str(request.customer_id),
            "related_product": [str(product_id) for product_id in request.product_ids],
            "related_product2": [
                str(product_id) for product_id in request.follow_up_product_ids
            ],
        }
        response = await self._submit(payload)
        return CustomerReactivationReceipt(
            _parse_receipt(
                response,
                expected_flow="cross_sell_products",
                expected_count=len(request.product_ids)
                + len(request.follow_up_product_ids),
                operation="customer reactivation",
            )
        )

    async def _submit(self, payload: dict[str, JsonValue]) -> httpx.Response:
        settings = self._settings() if callable(self._settings) else self._settings
        if self._http_client is not None:
            return await post_to_salesforce(
                self._http_client, settings, SalesforceEndpoint.MARKETING, payload
            )
        async with httpx.AsyncClient(follow_redirects=False) as client:
            return await post_to_salesforce(
                client, settings, SalesforceEndpoint.MARKETING, payload
            )


def _parse_receipt(
    response: httpx.Response, *, expected_flow: str, expected_count: int, operation: str
) -> tuple[str, ...]:
    if response.status_code != 201:
        raise SalesforceRequestException(
            f"Salesforce Marketing rejected {operation} (HTTP {response.status_code})",
            remote_status=response.status_code,
        )
    try:
        body = response.json()
        records = body["recordIds"]
        count = body["recordsCreated"]
        if (
            body["success"] is not True
            or body["flow"] != expected_flow
            or type(count) is not int
            or count != expected_count
            or not isinstance(records, list)
            or len(records) != count
            or not all(isinstance(record, str) and record.strip() for record in records)
        ):
            raise ValueError
    except (ValueError, TypeError, KeyError):
        raise SalesforceRequestException(
            f"Salesforce Marketing returned an invalid {operation} result"
        ) from None
    return tuple(records)
