from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class QuoteItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sku: str | None = None
    raw_name: str | None = None
    normalized_name: str | None = None
    unit: str | None = None
    quantity: Decimal | None = None
    unit_price_net: Decimal | None = None
    unit_price: Decimal | None = None
    price_basis: Literal['net', 'gross', 'unknown'] = 'unknown'
    total_net: Decimal | None = None
    vat_rate: Decimal | None = None

    @model_validator(mode='after')
    def legacy_net_basis(self):
        if self.unit_price is None and self.unit_price_net is not None:
            self.price_basis = 'net'
        return self

    @property
    def display_price(self) -> Decimal | None:
        return self.unit_price if self.unit_price is not None else self.unit_price_net

    @property
    def effective_price_basis(self) -> str:
        if self.unit_price is not None:
            # Two independently supplied prices are not a confirmed common basis.
            return self.price_basis if self.unit_price_net is None else 'unknown'
        return 'net' if self.unit_price_net is not None else 'unknown'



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
