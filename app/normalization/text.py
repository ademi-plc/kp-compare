import re
import unicodedata


_MULTIPLICATION_PATTERN = re.compile(r"(?<=\d)\s*x\s*(?=\d)")
_DASH_TRANSLATION = str.maketrans(
    {
        "‐": "-",
        "‑": "-",
        "‒": "-",
        "–": "-",
        "—": "-",
        "―": "-",
        "﹘": "-",
        "﹣": "-",
        "－": "-",
    }
)


def normalize_text(value: str | None) -> str | None:
    """Normalize Unicode text, whitespace, and case while preserving missing values."""
    if value is None:
        return None
    normalized = unicodedata.normalize("NFKC", value)
    normalized = re.sub(r"\s+", " ", normalized).strip().casefold()
    return normalized or None


def normalize_product_name(value: str | None) -> str | None:
    """Normalize product names without removing identifiers or specifications."""
    normalized = normalize_text(value)
    if normalized is None:
        return None

    normalized = normalized.translate(_DASH_TRANSLATION)
    normalized = normalized.replace("×", "x").replace("х", "x")
    normalized = _MULTIPLICATION_PATTERN.sub("x", normalized)
    return normalized
