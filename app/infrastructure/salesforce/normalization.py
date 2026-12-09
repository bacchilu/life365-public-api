"""Apply Salesforce-specific rules without changing application customer data."""

import re
from dataclasses import replace

from app.application.dtos.customer_integration.customer import IntegrationCustomerData
from app.application.exceptions import InvalidCustomerDataException

_SECONDARY_PHONE_LIMIT = 40
_PHONE_FORMATTING = re.compile(r"[ \t().-]+")
_PHONE_NUMBER = re.compile(r"\+?[0-9]{3,15}")
_PHONE_SEPARATOR = re.compile(r"[;|\r\n]+|[ \t]+/[ \t]+")
_EMAIL_SUFFIX = re.compile(r"[^@\s/]+@[^@\s/]+\.[^@\s/]+")


def _boolean_or_default(value: bool | None, *, default: bool = False) -> bool:
    return default if value is None else value


def _compact_phone(value: str) -> str | None:
    number = _PHONE_FORMATTING.sub("", value.strip())
    return number if _PHONE_NUMBER.fullmatch(number) else None


def _normalize_secondary_phone(value: str | None) -> str | None:
    if value is None or len(value) <= _SECONDARY_PHONE_LIMIT:
        return value

    # Some Life365 records store a phone and an email in the same field.
    phone, slash, suffix = value.partition("/")
    parts = (
        (phone,)
        if slash and _EMAIL_SUFFIX.fullmatch(suffix.strip())
        else tuple(_PHONE_SEPARATOR.split(value))
    )

    first = _compact_phone(parts[0])
    if first is not None and all(
        _compact_phone(part) is not None for part in parts[1:]
    ):
        return first

    raise InvalidCustomerDataException(
        "company.secondaryPhone exceeds Salesforce's 40-character limit "
        "and cannot be safely normalized"
    )


def normalize_customer_data(data: IntegrationCustomerData) -> IntegrationCustomerData:
    company = data.company
    phone = _normalize_secondary_phone(company.secondary_phone)
    if phone != company.secondary_phone:
        company = replace(company, secondary_phone=phone)

    contact = data.primary_contact
    emails = tuple(item for item in contact.additional_emails if item.email.strip())
    if len(emails) != len(contact.additional_emails):
        contact = replace(contact, additional_emails=emails)

    preferences = data.communication_preferences
    registration = data.registration
    settings = data.operational_settings
    return replace(
        data,
        company=company,
        primary_contact=contact,
        communication_preferences=replace(
            preferences,
            newsletter=_boolean_or_default(preferences.newsletter),
            privacy_registered=_boolean_or_default(preferences.privacy_registered),
            rules_registered=_boolean_or_default(preferences.rules_registered),
        ),
        registration=replace(
            registration, verified=_boolean_or_default(registration.verified)
        ),
        operational_settings=replace(
            settings,
            disable_quantity_delivery=_boolean_or_default(
                settings.disable_quantity_delivery
            ),
            prepaid_returns=_boolean_or_default(settings.prepaid_returns, default=True),
            disable_sale_limit=_boolean_or_default(settings.disable_sale_limit),
        ),
    )
