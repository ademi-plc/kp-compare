from decimal import Decimal
from itertools import permutations

import pytest

from app.comparison.engine import ComparisonEngine, compare_documents
from app.domain.models import QuoteDocument, QuoteItem


def document(identifier: str, price: int | None = 100, **kwargs) -> QuoteDocument:
    item = QuoteItem(raw_name="Труба ПВХ 50х20", unit="шт", quantity=2, unit_price_net=price)
    return QuoteDocument(id=identifier, source_file=f"{identifier}.xlsx", vendor_name=identifier,
                         currency=kwargs.pop("currency", "RUB"), items=kwargs.pop("items", [item]), **kwargs)


def test_prices_and_exact_normalized_name() -> None:
    a, b = document("a"), document("b", 125)
    b.items[0].raw_name = "Труба ПВХ 50 × 20"
    result = compare_documents([a, b])
    group, = result.matched_items
    assert group.match_type == "exact_name" and group.confidence == 1
    assert group.canonical_name == "труба пвх 50x20"
    assert group.cheapest_document_id == "a" and group.cheapest_vendor_name == "a"
    assert group.lowest_unit_price == Decimal(100)
    assert group.highest_unit_price == Decimal(125)
    assert group.absolute_price_difference == Decimal(25)
    assert group.percentage_price_difference == Decimal(25)
    assert result.model_dump(mode="json")["matched_items"][0]["lowest_unit_price"] == "100"


def test_exact_sku_and_source_not_mutated() -> None:
    a, b = document("a"), document("b")
    a.items[0].sku, b.items[0].sku = " A-1 ", "a-1"
    b.items[0].raw_name = "Другое название"
    before = [d.model_dump() for d in (a, b)]
    group, = compare_documents([a, b]).matched_items
    assert group.match_type == "exact_sku"
    assert [d.model_dump() for d in (a, b)] == before
    group.offers[0].raw_name = "Modified result"
    assert a.model_dump() == before[0]


def test_explicit_normalized_name() -> None:
    a, b = document("a"), document("b")
    a.items[0].normalized_name = b.items[0].normalized_name = "canonical"
    assert compare_documents([a, b]).matched_items[0].canonical_name == "canonical"


@pytest.mark.parametrize(("first", "second", "difference", "percentage"), [
    (100, 100, 0, 0), (0, 125, 125, None), (0, 0, 0, None),
])
def test_equal_and_zero_prices(first: int, second: int, difference: int, percentage: int | None) -> None:
    group, = compare_documents([document("a", first), document("b", second)]).matched_items
    assert group.absolute_price_difference == difference
    assert group.percentage_price_difference == percentage
    if first == second:
        assert group.cheapest_document_id is None


def test_missing_price_is_not_derived() -> None:
    a, b = document("a"), document("b", None)
    b.items[0].total_net = Decimal(200)
    group, = compare_documents([a, b]).matched_items
    assert group.lowest_unit_price is None and group.cheapest_document_id is None
    assert group.offers[1].unit_price_net is None
    assert group.percentage_price_difference is None


@pytest.mark.parametrize("currency", ["USD", None])
def test_currencies_block_price_and_total_winners(currency: str | None) -> None:
    result = compare_documents([document("a", total_gross=100), document("b", 125, currency=currency, total_gross=125)])
    assert len(result.matched_items) == 1
    assert result.matched_items[0].cheapest_document_id is None
    assert result.cheapest_total_document_id is None
    assert ("currencies_differ" if currency else "currency_missing") in result.warnings


@pytest.mark.parametrize("unit", ["кг", None])
def test_conflicting_units_block_matching_and_missing_units_block_prices(unit: str | None) -> None:
    a, b = document("a"), document("b")
    b.items[0].unit = unit
    result = compare_documents([a, b])
    if unit:
        assert not result.matched_items and len(result.unmatched_items) == 2
        assert 'exact_name_spec_conflict' in result.warnings
    else:
        group, = result.matched_items
        assert 'unit_missing' in group.warnings and group.cheapest_document_id is None


def test_different_quantities_use_unit_price_only() -> None:
    a, b = document("a", 100, total_gross=1000), document("b", 125, total_gross=125)
    a.items[0].quantity, b.items[0].quantity = Decimal(10), Decimal(1)
    a.items[0].total_net, b.items[0].total_net = Decimal(1000), Decimal(125)
    result = compare_documents([a, b])
    assert result.matched_items[0].cheapest_document_id == "a"
    assert result.cheapest_total_document_id is None
    assert "document_quantities_not_comparable" in result.warnings


@pytest.mark.parametrize("basis", ["total_net", "total_gross"])
def test_comparable_document_totals(basis: str) -> None:
    result = compare_documents([document("a", **{basis: 100}), document("b", **{basis: 125})])
    assert result.total_comparison_basis == basis
    assert result.cheapest_total_document_id == "a"
    assert result.cheapest_total_vendor_name == "a"


def test_gross_preferred_and_ties_have_no_single_winner() -> None:
    result = compare_documents([document("a", total_gross=120, total_net=90), document("b", total_gross=120, total_net=100)])
    assert result.total_comparison_basis == "total_gross"
    assert result.cheapest_total_document_id is None


def test_unmatched_items_and_differing_sets() -> None:
    a, b = document("a", total_gross=100), document("b", total_gross=125)
    a.items.append(QuoteItem(raw_name="Холодильник", quantity=1))
    result = compare_documents([a, b])
    unmatched, = result.unmatched_items
    assert unmatched.document_id == "a" and unmatched.raw_name == "Холодильник"
    assert result.cheapest_total_document_id is None
    assert "document_item_sets_differ" in result.warnings


def test_three_suppliers_and_input_order() -> None:
    docs = [document("a", 100), document("b", 125), document("c", 150)]
    expected = compare_documents(docs).model_dump()
    for order in permutations(docs):
        result = compare_documents(list(order))
        assert result.model_dump() == expected
        group, = result.matched_items
        assert len(group.offers) == 3
        assert group.absolute_price_difference == 50


def test_three_suppliers_partial_prices() -> None:
    group, = compare_documents([document("a"), document("b", 125), document("c", None)]).matched_items
    assert group.lowest_unit_price == 100
    assert "unit_price_missing" in group.warnings


@pytest.mark.parametrize("docs", [[], [document("a")]])
def test_minimum_two_documents(docs: list[QuoteDocument]) -> None:
    with pytest.raises(ValueError, match="минимум два"):
        compare_documents(docs)


def test_duplicate_ids() -> None:
    with pytest.raises(ValueError, match="уникальными"):
        compare_documents([document("a"), document("a")])


def test_original_engine_entrypoint() -> None:
    assert len(ComparisonEngine().compare(document("a"), document("b")).matched_items) == 1


def test_vendor_missing_and_no_items() -> None:
    a, b = document("a", items=[]), document("b", items=[])
    a.vendor_name = None
    result = compare_documents([a, b])
    assert result.matched_items == result.unmatched_items == []
    assert "vendor_name_missing" in result.warnings


def test_fuzzy_warning_and_conservative_totals() -> None:
    a, b = document("a", total_gross=100), document("b", total_gross=125)
    a.items[0].raw_name, b.items[0].raw_name = "Насос циркуляционный", "Насос циркуляционый"
    result = compare_documents([a, b])
    assert "fuzzy_match_used" in result.warnings
    assert result.cheapest_total_document_id is None


@pytest.mark.parametrize(("first", "second", "expected"), [
    (100, 125, "25.00"),
    (12500, 11900, "5.04"),
    (920, 850, "8.24"),
    (100, 100, "0.00"),
    (20000, 20001, "0.01"),  # Exactly 0.005% rounds half up.
])
def test_percentage_rounded_to_two_places(first: int, second: int, expected: str) -> None:
    group, = compare_documents([document("a", first), document("b", second)]).matched_items
    percentage = group.percentage_price_difference
    assert isinstance(percentage, Decimal)
    assert percentage == Decimal(expected)
    assert percentage.as_tuple().exponent == -2
