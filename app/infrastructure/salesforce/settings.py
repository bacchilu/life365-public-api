"""Explicit remote configuration; values are never included in error text."""

import os
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import dotenv_values

from app.application.exceptions import SalesforceConfigurationException


class SalesforceEndpoint(StrEnum):
    CUSTOMER = "/services/apexrest/customer/sync/"
    PRODUCT = "/services/apexrest/product/sync/"
    ORDER = "/services/apexrest/order/sync/"
    MARKETING = "/services/apexrest/marketing/products/"


def _environment() -> dict[str, str | None]:
    return {
        **dotenv_values(Path(__file__).resolve().parents[3] / ".env"),
        **os.environ,
    }


@dataclass(frozen=True, slots=True)
class SalesforceSettings:
    token_url: str
    customer_url: str
    client_id: str = field(repr=False)
    client_secret: str = field(repr=False)
    timeout_seconds: float = 30.0
    product_url: str | None = None
    order_url: str | None = None

    @property
    def marketing_products_url(self) -> str:
        token = urlsplit(self.token_url)
        return f"{token.scheme}://{token.netloc}{SalesforceEndpoint.MARKETING}"

    @property
    def order_sync_url(self) -> str:
        if self.order_url is not None:
            return self.order_url
        token = urlsplit(self.token_url)
        return f"{token.scheme}://{token.netloc}{SalesforceEndpoint.ORDER}"

    @property
    def product_sync_url(self) -> str:
        if self.product_url is not None:
            return self.product_url
        token = urlsplit(self.token_url)
        return f"{token.scheme}://{token.netloc}{SalesforceEndpoint.PRODUCT}"

    def __post_init__(self) -> None:
        try:
            token = urlsplit(self.token_url)
            customer = urlsplit(self.customer_url)
            product = urlsplit(self.product_sync_url)
            order = urlsplit(self.order_sync_url)
            token_origin = (token.hostname, token.port or 443)
            customer_origin = (customer.hostname, customer.port or 443)
            product_origin = (product.hostname, product.port or 443)
            order_origin = (order.hostname, order.port or 443)
        except ValueError:
            raise SalesforceConfigurationException(
                "Invalid Salesforce URL configuration"
            ) from None
        if any(
            url.scheme != "https"
            or not url.hostname
            or url.username
            or url.password
            or url.query
            or url.fragment
            for url in (token, customer, product, order)
        ):
            raise SalesforceConfigurationException(
                "Salesforce URLs must be absolute HTTPS URLs without credentials, query, or fragment"
            )
        if any(
            origin != token_origin
            for origin in (customer_origin, product_origin, order_origin)
        ):
            raise SalesforceConfigurationException(
                "Salesforce token and synchronization URLs must have the same origin"
            )
        if not self.client_id.strip() or not self.client_secret.strip():
            raise SalesforceConfigurationException(
                "Salesforce credentials must be configured"
            )
        if not 0 < self.timeout_seconds <= 120:
            raise SalesforceConfigurationException(
                "Salesforce timeout must be greater than zero and at most 120 seconds"
            )

    @classmethod
    def load(cls) -> "SalesforceSettings":
        values = _environment()
        token_url = values.get("SALESFORCE_SANDBOX_TOKEN_URL", "") or ""
        try:
            token = urlsplit(token_url)
            customer_url = (
                values.get("SALESFORCE_CUSTOMER_SYNC_URL")
                or f"{token.scheme}://{token.netloc}{SalesforceEndpoint.CUSTOMER}"
            )
            return cls(
                token_url,
                customer_url,
                values.get("SALESFORCE_SANDBOX_CLIENT_ID") or "",
                values.get("SALESFORCE_SANDBOX_CLIENT_SECRET") or "",
                float(values.get("SALESFORCE_TIMEOUT_SECONDS") or "30"),
                product_url=values.get("SALESFORCE_PRODUCT_SYNC_URL") or None,
                order_url=values.get("SALESFORCE_ORDER_SYNC_URL") or None,
            )
        except (ValueError, TypeError):
            raise SalesforceConfigurationException(
                "Invalid Salesforce connection configuration"
            ) from None


@dataclass(frozen=True, slots=True)
class SalesforceProductionSettings:
    """JWT Bearer credentials and the trusted origin of the production org."""

    token_url: str
    instance_url: str
    jwt_assertion: str = field(repr=False)
    timeout_seconds: float = 30.0

    def __post_init__(self) -> None:
        try:
            _https_origin(self.token_url, allow_path=True)
            _https_origin(self.instance_url)
        except ValueError:
            raise SalesforceConfigurationException(
                "Invalid Salesforce production token or instance URL"
            ) from None
        if not self.jwt_assertion.strip():
            raise SalesforceConfigurationException(
                "Salesforce production JWT assertion must be configured"
            )
        if not 0 < self.timeout_seconds <= 120:
            raise SalesforceConfigurationException(
                "Salesforce timeout must be greater than zero and at most 120 seconds"
            )

    def validate_instance_url(self, instance_url: str) -> str:
        """Return the canonical response origin only if it is the configured org."""
        received = _https_origin(instance_url)
        if received != _https_origin(self.instance_url):
            raise ValueError
        return received

    @classmethod
    def load(cls) -> "SalesforceProductionSettings":
        values = _environment()
        try:
            timeout = float(values.get("SALESFORCE_TIMEOUT_SECONDS") or "30")
        except ValueError:
            raise SalesforceConfigurationException(
                "Invalid Salesforce timeout configuration"
            ) from None
        return cls(
            token_url=values.get("SALESFORCE_PRODUCTION_TOKEN_URL") or "",
            instance_url=values.get("SALESFORCE_PRODUCTION_INSTANCE_URL") or "",
            jwt_assertion=values.get("SALESFORCE_PRODUCTION_JWT_ASSERTION") or "",
            timeout_seconds=timeout,
        )


type SalesforceConnectionSettings = SalesforceSettings | SalesforceProductionSettings


def _https_origin(value: str, *, allow_path: bool = False) -> str:
    if any(char.isspace() or char in "\\?#" for char in value):
        raise ValueError
    url = urlsplit(value)
    host = url.hostname
    port = url.port
    if (
        url.scheme != "https"
        or not host
        or url.username is not None
        or url.password is not None
        or (not allow_path and url.path not in ("", "/"))
    ):
        raise ValueError
    authority = f"[{host}]" if ":" in host else host
    return (
        f"https://{authority}" if port in (None, 443) else f"https://{authority}:{port}"
    )
