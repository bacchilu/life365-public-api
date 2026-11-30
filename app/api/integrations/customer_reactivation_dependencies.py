"""Compose customer reactivation with the database selected by the API."""

from collections.abc import Callable

from app.application.services.customer_reactivation_service import (
    CustomerReactivationService,
)
from app.infrastructure.data_mapper.connection import DATABASE_URL
from app.infrastructure.data_mapper.customer_reactivation import (
    PostgreSQLCustomerReactivationDataMapper,
)
from app.infrastructure.salesforce.marketing_client import SalesforceMarketingAPI
from app.infrastructure.salesforce.settings import (
    SalesforceConnectionSettings,
    SalesforceProductionSettings,
)


def build_customer_reactivation_service(
    connection_string: str, settings_loader: Callable[[], SalesforceConnectionSettings]
) -> CustomerReactivationService:
    return CustomerReactivationService(
        PostgreSQLCustomerReactivationDataMapper(connection_string),
        SalesforceMarketingAPI(settings_loader),
    )


async def get_customer_reactivation_service() -> CustomerReactivationService:
    return build_customer_reactivation_service(
        DATABASE_URL, SalesforceProductionSettings.load
    )
