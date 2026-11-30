"""Local data and sessions; outbound calls go to Salesforce UAT."""

from app.api.integrations.customer_reactivation_dependencies import (
    build_customer_reactivation_service,
)
from app.api.integrations.order_cross_sell_dependencies import (
    build_order_cross_sell_service,
)
from app.application.services.auth_service import AuthService
from app.application.services.customer_export_service import CustomerExportService
from app.application.services.customer_reactivation_service import (
    CustomerReactivationService,
)
from app.application.services.customer_service import CustomerService
from app.application.services.customer_synchronization_service import (
    CustomerSynchronizationService,
)
from app.application.services.health_service import HealthService
from app.application.services.order_cross_sell_service import OrderCrossSellService
from app.application.services.order_export_service import OrderExportService
from app.application.services.order_service import OrderService
from app.application.services.product_export_service import ProductExportService
from app.application.services.products_service import ProductsService
from app.infrastructure.auth import PyJWTTokenCodec
from app.infrastructure.data_mapper import (
    CheckDataMapper,
    CredentialsDataMapper,
    InMemoryTokenSessionDataMapper,
    PostgreSQLCustomersDataMapper,
    PostgreSQLOrdersDataMapper,
    ProductsDataMapper,
)
from app.infrastructure.data_mapper.customer_export import (
    PostgreSQLCustomerExportDataMapper,
)
from app.infrastructure.data_mapper.customer_sync.customers import (
    PostgreSQLCustomerDataMapper,
)
from app.infrastructure.data_mapper.customer_sync.unit_of_work import (
    PostgreSQLCustomerSynchronizationUnitOfWork,
)
from app.infrastructure.data_mapper.order_export import PostgreSQLOrderExportDataMapper
from app.infrastructure.data_mapper.product_export import (
    PostgreSQLProductExportDataMapper,
)
from app.infrastructure.disabled_portal_api import DisabledLife365PortalAPI
from app.infrastructure.salesforce import (
    SalesforceCustomerAPI,
    SalesforceOrderAPI,
    SalesforceProductAPI,
    SalesforceSettings,
)

from .settings import SandboxSettings


class SandboxServices:
    def __init__(self, settings: SandboxSettings) -> None:
        self._settings = settings
        connection = settings.database_connection
        self.auth = AuthService(
            credentials_gateway=CredentialsDataMapper(connection),
            token_session_gateway=InMemoryTokenSessionDataMapper(),
            token_codec=PyJWTTokenCodec(
                settings.jwt_secret,
                issuer="life365-sandbox",
                audience="life365-public-api:sandbox",
            ),
        )
        self.customers = CustomerService(PostgreSQLCustomersDataMapper(connection))
        self.orders = OrderService(PostgreSQLOrdersDataMapper(connection))
        self.products = ProductsService(
            ProductsDataMapper(connection), DisabledLife365PortalAPI()
        )
        self.health = HealthService(CheckDataMapper(connection))

    def customer_export(self) -> CustomerExportService:
        return CustomerExportService(
            PostgreSQLCustomerExportDataMapper(self._settings.database_connection),
            SalesforceCustomerAPI(SalesforceSettings.load()),
        )

    def product_export(self) -> ProductExportService:
        return ProductExportService(
            PostgreSQLProductExportDataMapper(self._settings.database_connection),
            SalesforceProductAPI(SalesforceSettings.load()),
        )

    def order_export(self) -> OrderExportService:
        return OrderExportService(
            PostgreSQLOrderExportDataMapper(self._settings.database_connection),
            SalesforceOrderAPI(SalesforceSettings.load()),
        )

    def order_cross_sell(self) -> OrderCrossSellService:
        return build_order_cross_sell_service(
            self._settings.database_connection, SalesforceSettings.load
        )

    def customer_reactivation(self) -> CustomerReactivationService:
        return build_customer_reactivation_service(
            self._settings.database_connection, SalesforceSettings.load
        )

    def customer_synchronization(
        self, client_ip: str | None
    ) -> CustomerSynchronizationService:
        return CustomerSynchronizationService(
            PostgreSQLCustomerSynchronizationUnitOfWork(
                connection_string=self._settings.database_connection,
                fingerprint_secret=self._settings.fingerprint_secret,
                customer_mapper_factory=lambda cur: PostgreSQLCustomerDataMapper(
                    cur, registration_ip=client_ip
                ),
            )
        )
