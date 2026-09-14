"""Public, serializable comparison results. Money remains Decimal."""
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.domain.models import QuoteItem, ExtractionDiagnostics

MatchType = Literal["exact_sku", "exact_name", "fuzzy"]


class Offer(QuoteItem):
    document_id: str
    vendor_name: str | None = None


class DocumentSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    vendor_name: str | None = None
    source_file: str
    diagnostics: ExtractionDiagnostics | None = None
    currency: str | None = None
    total_net: Decimal | None = None
    total_gross: Decimal | None = None
    delivery_cost: Decimal | None = None
    delivery_terms: str | None = None
    payment_terms: str | None = None
    lead_time_days: int | None = None


class MatchedItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    canonical_name: str | None = None
    match_type: MatchType
    confidence: float = Field(ge=0, le=1)
    offers: list[Offer]
    cheapest_document_id: str | None = None
    cheapest_vendor_name: str | None = None
    lowest_unit_price: Decimal | None = None
    highest_unit_price: Decimal | None = None
    absolute_price_difference: Decimal | None = None
    percentage_price_difference: Decimal | None = None
    warnings: list[str] = Field(default_factory=list)


class ComparisonResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    documents: list[DocumentSummary]
    matched_items: list[MatchedItem] = Field(default_factory=list)
    unmatched_items: list[Offer] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    total_comparison_basis: Literal["total_gross", "total_net"] | None = None
    cheapest_total_document_id: str | None = None
    cheapest_total_vendor_name: str | None = None
