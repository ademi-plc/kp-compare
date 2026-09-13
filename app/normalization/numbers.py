import math
import re
from decimal import Decimal, InvalidOperation


_NUMBER_PATTERN = re.compile(r"[+-]?\d(?:[\d\s.,]*\d)?")


def _parse_number_text(value: str) -> Decimal | None:
    candidate = value.strip()
    if not candidate:
        return None

    sign = ""
    if candidate[0] in "+-":
        sign, candidate = candidate[0], candidate[1:]
    if not any(character in candidate for character in ".,"):
        space_groups = re.split(r"\s+", candidate)
        if len(space_groups) > 1 and not all(len(group) == 3 for group in space_groups[1:]):
            return None
    candidate = re.sub(r"\s+", "", candidate)
    if not candidate or not candidate.replace(".", "").replace(",", "").isdigit():
        return None

    separators = [character for character in candidate if character in ".,"]
    if not separators:
        integer_part, fractional_part = candidate, ""
    elif "." in candidate and "," in candidate:
        decimal_separator = "." if candidate.rfind(".") > candidate.rfind(",") else ","
        integer_part, fractional_part = candidate.rsplit(decimal_separator, 1)
        integer_part = integer_part.replace(".", "").replace(",", "")
    elif candidate.count(separators[0]) > 1:
        groups = candidate.split(separators[0])
        if not all(len(group) == 3 for group in groups[1:]):
            return None
        integer_part, fractional_part = "".join(groups), ""
    else:
        separator = separators[0]
        integer_part, fractional_part = candidate.split(separator, 1)
        if len(fractional_part) == 3 and " " not in value:
            return None

    if not integer_part.isdigit() or fractional_part and not fractional_part.isdigit():
        return None
    number = f"{sign}{integer_part}"
    if fractional_part:
        number += f".{fractional_part}"
    try:
        return Decimal(number)
    except InvalidOperation:
        return None


def parse_decimal(value: str | int | float | Decimal | None) -> Decimal | None:
    """Parse a number or money-like string without using binary float arithmetic."""
    if value is None:
        return None
    if isinstance(value, Decimal):
        return value if value.is_finite() else None
    if isinstance(value, float):
        return Decimal(str(value)) if math.isfinite(value) else None
    if isinstance(value, int):
        return Decimal(value)
    if not isinstance(value, str):
        return None

    matches = list(_NUMBER_PATTERN.finditer(value))
    if len(matches) != 1:
        return None
    return _parse_number_text(matches[0].group())


def parse_percentage(value: str | int | float | Decimal | None) -> Decimal | None:
    """Parse a percentage and return its value in percentage points."""
    if isinstance(value, str) and "%" not in value:
        return None
    return parse_decimal(value)
