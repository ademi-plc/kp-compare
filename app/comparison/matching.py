"""Deterministic complete-link grouping with mutual, unambiguous candidates."""
import re
from dataclasses import dataclass

from rapidfuzz.fuzz import ratio

from app.comparison.models import MatchType, Offer
from app.normalization.text import normalize_product_name, normalize_text

FUZZY_THRESHOLD = 90.0
FUZZY_MARGIN = 5.0


@dataclass(frozen=True, slots=True)
class ItemMatch:
    left_index: int
    right_index: int
    score: float


def match_names(left: str, right: str) -> ItemMatch | None:
    """Keep the original exact-name helper available."""
    if not left or not right or left.casefold() != right.casefold():
        return None
    return ItemMatch(0, 0, 1.0)


def normalize_sku(value: str | None) -> str | None:
    if value is None:
        return None
    return value.strip().casefold() or None


def product_name(offer: Offer) -> str | None:
    return offer.normalized_name or normalize_product_name(offer.raw_name)


def spec_conflict(left: Offer, right: Offer) -> bool:
    units = [normalize_text(o.unit) for o in (left, right)]
    if all(units) and units[0] != units[1]:
        return True
    # Raw names remain evidence even when clients supply normalized_name.
    for a in (left.raw_name, left.normalized_name):
        for b in (right.raw_name, right.normalized_name):
            if a and b:
                models_a = re.findall(r'(?:модель|model)\s+([\w-]+)', normalize_product_name(a))
                models_b = re.findall(r'(?:модель|model)\s+([\w-]+)', normalize_product_name(b))
                if models_a and models_b and models_a != models_b:
                    return True
                x = re.findall(r"\d+(?:[.,]\d+)?", normalize_product_name(a))
                y = re.findall(r"\d+(?:[.,]\d+)?", normalize_product_name(b))
                if x and y and x != y:
                    return True
    return False


def fuzzy_score(left: Offer, right: Offer) -> float:
    a, b = product_name(left), product_name(right)
    if not a or not b or spec_conflict(left, right):
        return 0.0
    # Similar spelling must not erase differing dimensions/model numbers.
    if re.findall(r"\d+(?:[.,]\d+)?", a) != re.findall(r"\d+(?:[.,]\d+)?", b):
        return 0.0
    if left.sku and right.sku and normalize_sku(left.sku) != normalize_sku(right.sku):
        return 0.0
    return ratio(a, b)


@dataclass
class MatchGroup:
    offers: list[Offer]
    match_type: MatchType = "exact_sku"
    confidence: float = 1.0

    @property
    def documents(self) -> set[str]:
        return {offer.document_id for offer in self.offers}


def _score(left: MatchGroup, right: MatchGroup, stage: MatchType, warnings: set[str]) -> float:
    if left.documents & right.documents:
        return 0.0
    scores = []
    for a in left.offers:
        for b in right.offers:
            if stage == "exact_sku":
                key = normalize_sku(a.sku)
                scores.append(100.0 if key and key == normalize_sku(b.sku) else 0.0)
            elif stage == "exact_name":
                key = product_name(a)
                scores.append(100.0 if key and key == product_name(b) else 0.0)
            else:
                scores.append(fuzzy_score(a, b))
            if scores[-1] and spec_conflict(a, b):
                warnings.add(f'{stage}_spec_conflict')
                scores[-1] = 0.0
    return min(scores)


def _stage(groups: list[MatchGroup], stage: MatchType, warnings: set[str]) -> list[MatchGroup]:
    threshold = FUZZY_THRESHOLD if stage == "fuzzy" else 100.0
    scores = {(i, j): _score(a, b, stage, warnings)
              for i, a in enumerate(groups) for j, b in enumerate(groups) if i != j}
    accepted = set()
    for (i, j), score in scores.items():
        if score < threshold:
            continue
        # Candidates from different suppliers can all join. Only candidates
        # competing for the same supplier's slot make a match ambiguous.
        competitors = [scores[i, target] for target in range(len(groups))
                       if target not in (i, j)
                       and groups[target].documents & groups[j].documents]
        margin = FUZZY_MARGIN if stage == "fuzzy" else 0.0
        if competitors and (max(competitors) >= score or score - max(competitors) < margin):
            warnings.add("ambiguous_fuzzy_candidates" if stage == "fuzzy" else "ambiguous_exact_candidates")
            continue
        accepted.add((i, j))
    clusters: list[list[int]] = [[i] for i in range(len(groups))]
    for i, j in sorted(accepted, key=lambda pair: (-scores[pair], pair)):
        left = next(cluster for cluster in clusters if i in cluster)
        right = next(cluster for cluster in clusters if j in cluster)
        if left is right:
            continue
        if all((a, b) in accepted and (b, a) in accepted for a in left for b in right):
            left.extend(right)
            clusters.remove(right)
    result = []
    for cluster in clusters:
        if len(cluster) == 1:
            result.append(groups[cluster[0]])
            continue
        confidence = min([groups[i].confidence for i in cluster] +
                         [scores[a, b] / 100 for a in cluster for b in cluster if a != b])
        result.append(MatchGroup(
            offers=[offer for i in cluster for offer in groups[i].offers],
            match_type=stage, confidence=confidence,
        ))
    return result


def match_offers(offers: list[Offer]) -> tuple[list[MatchGroup], list[str]]:
    groups = [MatchGroup([offer]) for offer in offers]
    warnings: set[str] = set()
    for stage in ("exact_sku", "exact_name", "fuzzy"):
        groups = _stage(groups, stage, warnings)
    return groups, sorted(warnings)
