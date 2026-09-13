from decimal import Decimal, InvalidOperation


def parse_decimal(value: str | int | float | Decimal | None) -> Decimal | None:
    """Convert a scalar to Decimal, returning None for missing input."""
    if value is None:
        return None
    if isinstance(value, str):
        value = value.replace(" ", "").replace(",", ".")
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
