import math
import re
from decimal import Decimal, InvalidOperation


_NUMBER_PATTERN = re.compile(r"[+-]?\d(?:[\d\s.,']*\d)?")


def _parse_number_text(value: str) -> Decimal | None:
    candidate = value.strip()
    if not candidate:
        return None

    sign = ""
    if candidate[0] in "+-":
        sign, candidate = candidate[0], candidate[1:]
    candidate = re.sub(r"\s", " ", candidate)
    fractional_part = ""
    punctuation = [char for char in candidate if char in ".,"]
    integer_part = candidate
    if "." in candidate and "," in candidate:
        separator = "." if candidate.rfind(".") > candidate.rfind(",") else ","
        integer_part, fractional_part = candidate.rsplit(separator, 1)
    elif punctuation and candidate.count(punctuation[0]) == 1:
        integer_part, fractional_part = candidate.split(punctuation[0])
        if len(fractional_part) == 3 and not any(char in integer_part for char in " '"):
            return None
    # Only one kind of thousands separator is allowed, with groups of three.
    separators = {char for char in integer_part if not char.isdigit()}
    if separators:
        if len(separators) != 1:
            return None
        separator = next(iter(separators))
        if separator not in " '.,":
            return None
        groups = integer_part.split(separator)
        if not (1 <= len(groups[0]) <= 3 and all(len(group) == 3 for group in groups[1:])):
            return None
        integer_part = "".join(groups)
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
    if value is None or isinstance(value, bool):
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
