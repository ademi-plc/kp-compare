from datetime import date
from decimal import Decimal

from app.domain.models import QuoteDocument, QuoteItem


def test_quote_item_defaults_unknown_values_to_none() -> None:
    item = QuoteItem()

    assert item.sku is None
    assert item.quantity is None
    assert item.total_net is None


def test_quote_document_accepts_typed_values() -> None:
    document = QuoteDocument(
        id="quote-1",
        source_file="supplier.xlsx",
        quote_date="2026-09-13",
        items=[{"raw_name": " Кабель ", "quantity": "2.5"}],
        total_net="100.00",
    )

    assert document.quote_date == date(2026, 9, 13)
    assert document.items[0].quantity == Decimal("2.5")
    assert document.total_net == Decimal("100.00")
    assert document.vendor_name is None
