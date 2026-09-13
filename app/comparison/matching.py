from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ItemMatch:
    left_index: int
    right_index: int
    score: float


def match_names(left: str, right: str) -> ItemMatch | None:
    """Return an exact normalized-name match; fuzzy matching comes later."""
    if not left or not right or left.casefold() != right.casefold():
        return None
    return ItemMatch(left_index=0, right_index=0, score=1.0)
