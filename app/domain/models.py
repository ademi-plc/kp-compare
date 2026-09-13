from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field


class QuoteItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sku: str | None = None
    raw_name: str | None = None
    normalized_name: str | None = None
    unit: str | None = None
    quantity: Decimal | None = None
    unit_price_net: Decimal | None = None
    total_net: Decimal | None = None
    vat_rate: Decimal | None = None


class QuoteDocument(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    source_file: str
    vendor_name: str | None = None
    quote_number: str | None = None
    quote_date: date | None = None
    currency: str | None = None
    items: list[QuoteItem] = Field(default_factory=list)
    total_net: Decimal | None = None
    vat_amount: Decimal | None = None
    total_gross: Decimal | None = None
    delivery_cost: Decimal | None = None
    delivery_terms: str | None = None
    payment_terms: str | None = None
    lead_time_days: int | None = None
    warranty: str | None = None
    raw_text: str | None = None
