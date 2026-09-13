import re


def normalize_text(value: str | None) -> str | None:
    """Trim text and collapse whitespace while preserving missing values."""
    if value is None:
        return None
    normalized = re.sub(r"\s+", " ", value).strip()
    return normalized or None
