"""Outbound Salesforce rules leave the original customer data intact."""

from copy import deepcopy
from dataclasses import fields, replace

import pytest

from app.application.dtos.customer_integration.profile import IntegrationAdditionalEmail
from app.application.exceptions import InvalidCustomerDataException
from app.infrastructure.salesforce.normalization import normalize_customer_data
from tests.test_customer_export_service import customer_data


@pytest.mark.parametrize(
    ("section", "name", "default"),
    [
        ("communication_preferences", "newsletter", False),
        ("communication_preferences", "privacy_registered", False),
        ("communication_preferences", "rules_registered", False),
        ("registration", "verified", False),
        ("operational_settings", "disable_quantity_delivery", False),
        ("operational_settings", "prepaid_returns", True),
        ("operational_settings", "disable_sale_limit", False),
    ],
)
@pytest.mark.parametrize("value", [None, False, True])
def test_normalization_converts_only_null_boolean_values(
    section: str, name: str, default: bool, value: bool | None
) -> None:
    original = customer_data()
    original_section = replace(getattr(original, section), **{name: value})
    original = replace(original, **{section: original_section})
    before = deepcopy(original)

    normalized = normalize_customer_data(original)

    expected = value if value is not None else default
    assert normalized == replace(
        before,
        **{section: replace(getattr(before, section), **{name: expected})},
    )
    assert normalized is not original
    assert getattr(getattr(normalized, section), name) is expected
    assert original == before
    assert getattr(original_section, name) is value
    for item in fields(original):
        if item.name not in {
            "communication_preferences",
            "registration",
            "operational_settings",
        }:
            assert getattr(normalized, item.name) is getattr(original, item.name)


def test_other_nulls_and_extension_values_are_unchanged() -> None:
    original = customer_data()
    original = replace(
        original,
        communication_preferences=replace(
            original.communication_preferences,
            newsletter=None,
            privacy_registered=None,
            rules_registered=None,
        ),
        company=replace(original.company, website=None),
        registration=replace(
            original.registration, registered_at=None, verified=None, last_login_at=None
        ),
        operational_settings=replace(
            original.operational_settings,
            disable_quantity_delivery=None,
            prepaid_returns=None,
            disable_sale_limit=None,
        ),
        extensions=replace(
            original.extensions,
            parameters={
                "privacyRegistered": None,
                "rulesRegistered": None,
                "flag": False,
                "zero": 0,
                "text": "",
                "items": [],
            },
        ),
    )
    before = deepcopy(original)

    normalized = normalize_customer_data(original)

    assert normalized.communication_preferences.newsletter is False
    assert normalized.registration.verified is False
    assert normalized.operational_settings.disable_quantity_delivery is False
    assert normalized.operational_settings.prepaid_returns is True
    assert normalized.operational_settings.disable_sale_limit is False
    assert normalized.company.website is None
    assert normalized.registration.registered_at is None
    assert normalized.registration.last_login_at is None
    assert normalized.extensions is original.extensions
    assert normalized.communication_preferences.privacy_registered is False
    assert normalized.communication_preferences.rules_registered is False
    assert original == before


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, None),
        ("", ""),
        ("0" * 40, "0" * 40),
        ("+39 (02) 1234567", "+39 (02) 1234567"),
        ("+39" + " " * 35 + "(02) 1234567", "+39021234567"),
        ("012345678; +39" + " " * 30 + "(02) 1234567", "012345678"),
        ("012345678/privacy-test@integration.example", "012345678"),
    ],
)
def test_secondary_phone_never_cuts_a_number(
    value: str | None, expected: str | None
) -> None:
    original = customer_data()
    company = replace(original.company, secondary_phone=value)
    original = replace(original, company=company)

    normalized = normalize_customer_data(original)

    assert normalized.company == replace(company, secondary_phone=expected)
    assert original.company.secondary_phone == value


@pytest.mark.parametrize(
    "value",
    [
        "0" * 41,
        "0123456789" + " " * 30 + "0123456789",
        "012345678/" + "unexpected-text" * 3,
        "012345678; " + "unexpected-text" * 3,
    ],
)
def test_secondary_phone_rejects_ambiguous_values_without_exposing_them(
    value: str,
) -> None:
    original = customer_data()
    original = replace(
        original, company=replace(original.company, secondary_phone=value)
    )

    with pytest.raises(
        InvalidCustomerDataException, match="company.secondaryPhone"
    ) as exc:
        normalize_customer_data(original)

    assert value not in str(exc.value)


def test_filters_only_blank_additional_emails() -> None:
    original = customer_data()
    first = IntegrationAdditionalEmail("first@example.org", True, False, None)
    second = IntegrationAdditionalEmail("second@example.org", False, True, "second")
    blank = IntegrationAdditionalEmail("", True, True, None)
    whitespace = replace(blank, email=" \t\n")
    emails = (blank, first, whitespace, second)
    contact = replace(original.primary_contact, additional_emails=emails)
    original = replace(original, primary_contact=contact)

    normalized = normalize_customer_data(original)

    assert normalized.primary_contact == replace(
        contact, additional_emails=(first, second)
    )
    assert original.primary_contact.additional_emails == emails
    assert normalize_customer_data(normalized) == normalized


def test_normalization_is_idempotent() -> None:
    original = customer_data()
    original = replace(
        original,
        communication_preferences=replace(
            original.communication_preferences,
            privacy_registered=None,
            rules_registered=None,
        ),
    )
    normalized = normalize_customer_data(original)

    assert normalize_customer_data(normalized) == normalized
