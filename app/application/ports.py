from collections.abc import Mapping
from types import TracebackType
from typing import Protocol, Self

from app.application.domain import (
    Customer,
    Order,
    PrincipalIdentity,
    Product,
    TokenSession,
)
from app.application.dtos import ProductRecommendation
from app.application.dtos.customer_integration.customer import IntegrationCustomerData
from app.application.dtos.customer_integration.customer_patch import CustomerUpdatedData
from app.application.dtos.customer_integration.events import (
    CustomerIntegrationEvent,
    CustomerSynchronizationResult,
)
from app.application.dtos.customer_integration.export import (
    CustomerExportEvent,
    CustomerExportResult,
)
from app.application.dtos.customer_reactivation import (
    CustomerReactivationReceipt,
    CustomerReactivationRequest,
)
from app.application.dtos.order_cross_sell import (
    OrderCrossSellReceipt,
    OrderCrossSellRequest,
    OrderCrossSellState,
)
from app.application.dtos.order_integration import (
    IntegrationOrderData,
    OrderExportEvent,
    OrderExportResult,
)
from app.application.dtos.product_integration import (
    IntegrationProductData,
    ProductExportEvent,
    ProductExportResult,
)


class CheckGateway(Protocol):
    async def check_db(self) -> bool: ...


class ProductsGateway(Protocol):
    async def get_products(
        self, limit: int = 100, offset: int = 0
    ) -> list[Product]: ...

    async def get_product(self, product_id: int) -> Product: ...


class CustomersGateway(Protocol):
    async def get_customers(
        self, limit: int = 100, offset: int = 0
    ) -> list[Customer]: ...


class CustomerExportReader(Protocol):
    async def get_customer(
        self, reference_id: int
    ) -> IntegrationCustomerData | None: ...


class SalesforceCustomerGateway(Protocol):
    async def send_customer(
        self, event: CustomerExportEvent
    ) -> CustomerExportResult: ...


class ProductExportReader(Protocol):
    async def get_product(self, reference_id: int) -> IntegrationProductData | None: ...

    async def product_exists(self, reference_id: int) -> bool: ...


class SalesforceProductGateway(Protocol):
    async def send_product(self, event: ProductExportEvent) -> ProductExportResult: ...


class OrderExportReader(Protocol):
    async def get_order(self, reference_id: int) -> IntegrationOrderData | None: ...

    async def order_exists(self, reference_id: int) -> bool: ...


class SalesforceOrderGateway(Protocol):
    async def send_order(self, event: OrderExportEvent) -> OrderExportResult: ...


class OrderCrossSellReader(Protocol):
    async def get_cross_sell_state(
        self, order_id: int
    ) -> OrderCrossSellState | None: ...


class SalesforceMarketingGateway(Protocol):
    async def send_order_cross_sell(
        self, request: OrderCrossSellRequest
    ) -> OrderCrossSellReceipt: ...


class CustomerReactivationReader(Protocol):
    async def is_inactive(self, customer_id: int) -> bool | None:
        """Return None if the customer does not exist, otherwise eligibility."""
        ...


class SalesforceCustomerReactivationGateway(Protocol):
    async def send_customer_reactivation(
        self, request: CustomerReactivationRequest
    ) -> CustomerReactivationReceipt: ...


class CustomerSynchronizationGateway(Protocol):
    async def customer_exists(self, reference_id: int) -> bool: ...

    async def get_customer(
        self, reference_id: int
    ) -> IntegrationCustomerData | None: ...

    async def create_customer(self, data: IntegrationCustomerData) -> int: ...

    async def update_customer(
        self, reference_id: int, data: CustomerUpdatedData
    ) -> None: ...


class ProcessedCustomerEventGateway(Protocol):
    async def get_processed_result(
        self, event: CustomerIntegrationEvent
    ) -> CustomerSynchronizationResult | None:
        """Return the result only when the stored event content is identical."""
        ...

    async def save_processed_result(
        self,
        event: CustomerIntegrationEvent,
        result: CustomerSynchronizationResult,
    ) -> None: ...


class CustomerSynchronizationUnitOfWork(Protocol):
    customers: CustomerSynchronizationGateway
    processed_events: ProcessedCustomerEventGateway

    async def __aenter__(self) -> Self: ...

    async def __aexit__(
        self,
        exception_type: type[BaseException] | None,
        exception: BaseException | None,
        traceback: TracebackType | None,
    ) -> None: ...

    async def commit(self) -> None: ...

    async def rollback(self) -> None: ...


class OrdersGateway(Protocol):
    async def get_orders(self, limit: int = 100, offset: int = 0) -> list[Order]: ...


class Life365APIGateway(Protocol):
    async def recommend_products(
        self,
        order_id: int | None = None,
        customer_id: int | None = None,
        *,
        limit: int | None = None,
    ) -> list[ProductRecommendation]: ...


class CredentialsGateway(Protocol):
    async def authenticate_internal_user(
        self, username: str, password: str
    ) -> PrincipalIdentity: ...

    async def authenticate_customer(
        self, username: str, password: str
    ) -> PrincipalIdentity: ...


class TokenSessionGateway(Protocol):
    async def register_token_session(self, session: TokenSession) -> None: ...

    async def get_token_session(self, token_id: str) -> TokenSession | None: ...

    async def is_token_known(self, token_id: str) -> bool: ...

    async def is_token_revoked(self, token_id: str) -> bool: ...

    async def revoke_token(self, token_id: str) -> None: ...


class TokenCodec(Protocol):
    def encode(self, claims: Mapping[str, object]) -> str: ...

    def decode(self, token: str) -> Mapping[str, object]: ...
