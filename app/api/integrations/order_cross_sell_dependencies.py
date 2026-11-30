"""Compose cross-selling with the database selected by the API environment."""

from collections.abc import Callable

from app.application.services.order_cross_sell_service import OrderCrossSellService
from app.infrastructure.data_mapper.connection import DATABASE_URL
from app.infrastructure.data_mapper.order_cross_sell import (
    PostgreSQLOrderCrossSellDataMapper,
)
from app.infrastructure.salesforce.marketing_client import SalesforceMarketingAPI
from app.infrastructure.salesforce.settings import (
    SalesforceConnectionSettings,
    SalesforceProductionSettings,
)


def build_order_cross_sell_service(
    connection_string: str, settings_loader: Callable[[], SalesforceConnectionSettings]
) -> OrderCrossSellService:
    return OrderCrossSellService(
        PostgreSQLOrderCrossSellDataMapper(connection_string),
        SalesforceMarketingAPI(settings_loader),
    )


async def get_order_cross_sell_service() -> OrderCrossSellService:
    return build_order_cross_sell_service(
        DATABASE_URL, SalesforceProductionSettings.load
    )
