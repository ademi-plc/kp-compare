from decimal import Decimal

import pytest

from app.normalization.numbers import parse_decimal, parse_percentage


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, None),
        (12500, Decimal("12500")),
        (12.5, Decimal("12.5")),
        (Decimal("12.500"), Decimal("12.500")),
        ("12 500", Decimal("12500")),
        ("12 500,00", Decimal("12500.00")),
        ("12 500.50", Decimal("12500.50")),
        ("12 500 ₽", Decimal("12500")),
        ("12 500 руб.", Decimal("12500")),
        ("12 500,00 руб.", Decimal("12500.00")),
        ("1 234 567,89", Decimal("1234567.89")),
        ("1\u00a0234\u00a0567,89", Decimal("1234567.89")),
        ("-1 250,50", Decimal("-1250.50")),
        ("1.234,56", Decimal("1234.56")),
        ("1,234.56", Decimal("1234.56")),
        ("EUR 1.234,56", Decimal("1234.56")),
    ],
)
def test_parse_decimal(value: object, expected: Decimal | None) -> None:
    assert parse_decimal(value) == expected  # type: ignore[arg-type]


@pytest.mark.parametrize("value", ["", "руб.", "нет данных", "1,234", "1.234", "1 2 3"])
def test_parse_decimal_returns_none_for_invalid_or_ambiguous_text(value: str) -> None:
    assert parse_decimal(value) is None


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, None),
        ("20%", Decimal("20")),
        ("20 %", Decimal("20")),
        ("7,5%", Decimal("7.5")),
        (20, Decimal("20")),
        (Decimal("12.50"), Decimal("12.50")),
    ],
)
def test_parse_percentage(value: object, expected: Decimal | None) -> None:
    assert parse_percentage(value) == expected  # type: ignore[arg-type]


@pytest.mark.parametrize("value", ["20", "нет данных", "20 рублей"])
def test_parse_percentage_requires_percent_sign_for_strings(value: str) -> None:
    assert parse_percentage(value) is None
