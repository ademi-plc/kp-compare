import pytest

from app.comparison.matching import fuzzy_score, match_offers, normalize_sku
from app.comparison.models import Offer


def offer(doc: str, name: str, sku: str | None = None) -> Offer:
    return Offer(document_id=doc, raw_name=name, sku=sku)


@pytest.mark.parametrize(("value", "expected"), [(None, None), ("  ", None), (" Ab-12 ", "ab-12"), ("A B", "a b")])
def test_sku_normalization(value: str | None, expected: str | None) -> None:
    assert normalize_sku(value) == expected


def test_fuzzy_obvious_typo() -> None:
    groups, _ = match_offers([offer("a", "Насос циркуляционный"), offer("b", "Насос циркуляционый")])
    group, = groups
    assert group.match_type == "fuzzy"
    assert 0.9 <= group.confidence < 1


@pytest.mark.parametrize(("left", "right"), [
    ("Труба ПВХ 50x20", "Труба ПВХ 50x25"),
    ("Насос модель 100", "Насос модель 101"),
    ("Хомут", "Холодильник"),
])
def test_weak_or_different_specifications(left: str, right: str) -> None:
    groups, _ = match_offers([offer("a", left), offer("b", right)])
    assert len(groups) == 2


def test_ambiguous_candidates_are_not_selected() -> None:
    groups, warnings = match_offers([
        offer("a", "Насос циркуляционный"),
        offer("b", "Насос циркуляционый"),
        offer("b", "Насос циркуляционныи"),
    ])
    assert all(len(group.offers) == 1 for group in groups)
    assert "ambiguous_fuzzy_candidates" in warnings


def test_mutual_ambiguity_and_one_to_one() -> None:
    groups, warnings = match_offers([
        offer("a", "Насос циркуляционый"),
        offer("a", "Насос циркуляционныи"),
        offer("b", "Насос циркуляционный"),
    ])
    assert len(groups) == 3
    assert "ambiguous_fuzzy_candidates" in warnings


def test_duplicate_exact_rows_are_not_arbitrarily_matched() -> None:
    groups, warnings = match_offers([offer("a", "Товар", "A"), offer("a", "Товар", "A"), offer("b", "Товар", "A")])
    assert len(groups) == 3
    assert "ambiguous_exact_candidates" in warnings


def test_sku_stage_has_priority_over_name() -> None:
    groups, _ = match_offers([offer("a", "Насос", "A"), offer("b", "Мотор", "A"), offer("b", "Насос", "B")])
    matched, = [group for group in groups if len(group.offers) > 1]
    assert matched.match_type == "exact_sku"
    assert [item.raw_name for item in matched.offers] == ["Насос", "Мотор"]


def test_group_can_extend_in_later_stage() -> None:
    groups, _ = match_offers([offer("a", "Товар", "A"), offer("b", "Товар", "A"), offer("c", "Товар")])
    group, = groups
    assert len(group.offers) == 3
    assert group.match_type == "exact_name"


def test_no_transitive_fuzzy_group() -> None:
    a, b, c = [offer(doc, name) for doc, name in [
        ("a", "abcdefghijabcdefghij"),
        ("b", "Xbcdefghijabcdefghij"),
        ("c", "XbcdefghijabcdYYYhij"),
    ]]
    assert fuzzy_score(a, c) < 90
    groups, _ = match_offers([a, b, c])
    assert all(len(group.offers) < 3 for group in groups)
    assert sum(len(group.offers) for group in groups) == 3
