"""Comparison orchestration and conservative Decimal price calculations."""
from decimal import Decimal, DecimalException, ROUND_HALF_UP, localcontext

from app.comparison.matching import match_offers, product_name
from app.comparison.models import ComparisonResult, DocumentSummary, MatchedItem, Offer
from app.domain.models import QuoteDocument
from app.normalization.text import normalize_product_name, normalize_text


def _currency_warnings(documents: list[QuoteDocument]) -> list[str]:
    currencies = {normalize_text(doc.currency) for doc in documents}
    warnings = []
    if None in currencies:
        warnings.append("currency_missing")
    if len(currencies - {None}) > 1:
        warnings.append("currencies_differ")
    return warnings


def _prices(group: MatchedItem, documents: dict[str, QuoteDocument]) -> None:
    group.warnings.extend(_currency_warnings([documents[o.document_id] for o in group.offers]))
    units = {normalize_text(o.unit) for o in group.offers}
    if None in units:
        group.warnings.append("unit_missing")
    if len(units - {None}) > 1:
        group.warnings.append("units_differ")
    bases = {o.effective_price_basis for o in group.offers if o.display_price is not None}
    if 'unknown' in bases:
        group.warnings.append('price_basis_unknown')
    if len(bases - {'unknown'}) > 1:
        group.warnings.append('price_basis_mismatch')
    if group.warnings:
        return
    priced = [o for o in group.offers if o.display_price is not None]
    if len(priced) < len(group.offers):
        group.warnings.append("unit_price_missing")
    if len(priced) < 2:
        return
    if any(not o.display_price.is_finite() or o.display_price < 0 for o in priced):
        group.warnings.append("invalid_unit_price")
        return
    low = min(o.display_price for o in priced)
    high = max(o.display_price for o in priced)
    group.lowest_unit_price, group.highest_unit_price = low, high
    # Include the full subtraction and the integer digits of the percentage.
    precision = max(len(low.as_tuple().digits), len(high.as_tuple().digits),
                    high.adjusted() - min(low.as_tuple().exponent, high.as_tuple().exponent)) + 10
    if precision > 10000:
        group.warnings.append("price_difference_out_of_range")
        return
    try:
        with localcontext() as context:
            context.prec = max(28, precision)
            group.absolute_price_difference = high - low
            if low > 0:
                group.percentage_price_difference = ((high - low) / low * Decimal(100)).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
    except DecimalException:
        group.warnings.append("price_difference_out_of_range")
        return
    winners = [o for o in priced if o.display_price == low]
    if len(winners) == 1:
        group.cheapest_document_id = winners[0].document_id
        group.cheapest_vendor_name = winners[0].vendor_name


def _totals(result: ComparisonResult, documents: list[QuoteDocument]) -> None:
    count = len(documents)
    same_items = bool(result.matched_items) and not result.unmatched_items and all(
        len(group.offers) == count for group in result.matched_items
    )
    if not same_items:
        result.warnings.append("document_item_sets_differ")
    same_quantities = all(
        None not in {o.quantity for o in group.offers}
        and len({o.quantity for o in group.offers}) == 1
        for group in result.matched_items
    )
    if not same_quantities:
        result.warnings.append("document_quantities_not_comparable")
    if (not same_items or not same_quantities or _currency_warnings(documents)
            or any("units_differ" in g.warnings or "unit_missing" in g.warnings
                   or g.match_type == "fuzzy" or any(w.startswith("price_basis_") for w in g.warnings) for g in result.matched_items)):
        result.warnings.append("document_totals_not_comparable")
        return
    for field in ("total_gross", "total_net"):
        values = [(doc, getattr(doc, field)) for doc in documents if getattr(doc, field) is not None]
        if len(values) < 2:
            continue
        if any(not value.is_finite() or value < 0 for _, value in values):
            result.warnings.append("invalid_document_total")
            return
        result.total_comparison_basis = field
        if len(values) < count:
            result.warnings.append("document_total_missing")
        lowest = min(value for _, value in values)
        winners = [doc for doc, value in values if value == lowest]
        if len(winners) == 1:
            result.cheapest_total_document_id = winners[0].id
            result.cheapest_total_vendor_name = winners[0].vendor_name
        return


def compare_documents(documents: list[QuoteDocument]) -> ComparisonResult:
    if len(documents) < 2:
        raise ValueError("Для сравнения требуется минимум два документа")
    if len({doc.id for doc in documents}) != len(documents):
        raise ValueError("Идентификаторы документов должны быть уникальными")
    documents = sorted(documents, key=lambda doc: doc.id)
    by_id = {doc.id: doc for doc in documents}
    offers = []
    for doc in documents:
        for item in doc.items:
            values = item.model_dump()
            values["normalized_name"] = item.normalized_name or normalize_product_name(item.raw_name)
            offers.append(Offer(document_id=doc.id, vendor_name=doc.vendor_name, **values))
    groups, warnings = match_offers(offers)
    result = ComparisonResult(
        documents=[DocumentSummary(**doc.model_dump(include=set(DocumentSummary.model_fields)))
                   for doc in documents],
        warnings=warnings + _currency_warnings(documents),
    )
    if any(not normalize_text(doc.vendor_name) for doc in documents):
        result.warnings.append("vendor_name_missing")
    for group in groups:
        if len(group.offers) == 1:
            result.unmatched_items.extend(group.offers)
            continue
        matched = MatchedItem(canonical_name=product_name(group.offers[0]),
                              match_type=group.match_type, confidence=group.confidence,
                              offers=group.offers)
        _prices(matched, by_id)
        if group.match_type == "fuzzy":
            matched.warnings.append("fuzzy_match_used")
        result.matched_items.append(matched)
        result.warnings.extend(matched.warnings)
    _totals(result, documents)
    result.warnings = sorted(set(result.warnings))
    return result


class ComparisonEngine:
    def compare(self, left: QuoteDocument, right: QuoteDocument) -> ComparisonResult:
        """Preserve the original two-document entry point."""
        return compare_documents([left, right])

    def compare_documents(self, documents: list[QuoteDocument]) -> ComparisonResult:
        return compare_documents(documents)
