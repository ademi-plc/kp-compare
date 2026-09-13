import pytest

from app.normalization.text import normalize_product_name, normalize_text


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, None),
        ("", None),
        ("   \t\n", None),
        ("  Насос   Grundfos  ", "насос grundfos"),
        ("\u00a0Труба\u00a050\u00a0×\u00a020\u00a0", "труба 50 × 20"),
        ("Много\nстрок\tс пробелами", "много строк с пробелами"),
        ("Straße ИНН", "strasse инн"),
        ("ＡВС", "aвс"),
    ],
)
def test_normalize_text(value: str | None, expected: str | None) -> None:
    assert normalize_text(value) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("Труба 50 × 20", "труба 50x20"),
        ("ТРУБА 50х20", "труба 50x20"),
        ("Труба 50 X 20", "труба 50x20"),
        ("Кабель А-В – 10 м", "кабель а-в - 10 м"),
        ("Артикул ABC-123/45", "артикул abc-123/45"),
        (None, None),
        ("  ", None),
    ],
)
def test_normalize_product_name(value: str | None, expected: str | None) -> None:
    assert normalize_product_name(value) == expected


def test_product_dimensions_are_compatible() -> None:
    values = ["Труба 50 × 20", "ТРУБА 50х20", "Труба 50 X 20"]

    assert {normalize_product_name(value) for value in values} == {"труба 50x20"}


@pytest.mark.parametrize(("value", "expected"), [
    ("Труба ПВХ 50х20", "труба пвх 50x20"),
    ("Труба 50 х 20", "труба 50x20"),
    ("ПВХ", "пвх"),
    ("Хомут", "хомут"),
    ("Холодильник", "холодильник"),
    ("Х × X", "х × x"),
])
def test_multiplication_normalization_preserves_letters(value: str, expected: str) -> None:
    assert normalize_product_name(value) == expected
