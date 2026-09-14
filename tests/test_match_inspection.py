from pathlib import Path

import pytest
from openpyxl import load_workbook

from app.exporters.comparison_xlsx import build_comparison_workbook
from tests.test_xlsx_export import sample


@pytest.mark.parametrize(('kind', 'explanation'), [('exact_sku', 'Совпадает артикул'),
    ('exact_name', 'Совпадает название'), ('fuzzy', 'Названия похожи')])
def test_explanations(kind, explanation):
    script = Path('app/web/static/app.js').read_text()
    assert f'group.match_type === "{kind}") return "{explanation}"' in script
    assert 'Сходство названий:' in script
    assert 'Вероятность правильного' not in script


def test_review_rule_and_accessible_controls():
    script = Path('app/web/static/app.js').read_text()
    assert 'return group.match_type === "fuzzy" || Boolean(group.warnings?.length);' in script
    assert 'if (needsMatchReview(group)) name.append' in script
    assert 'toggle.type = "button"' in script
    assert 'aria-expanded' in script and 'aria-controls' in script
    assert 'detailsCell.colSpan = result.documents.length + 2' in script
    assert 'renderOfferDetails(group, result)' in script
    assert 'filter.checked && !pair.review' in script
    assert 'renderWarnings(group.warnings, warnings, true)' in script


def test_safe_details_and_missing_fields():
    script = Path('app/web/static/app.js').read_text()
    section = script.split('  function renderOfferDetails',1)[1].split('  function renderMatchedItems',1)[0]
    for field in ('offer.raw_name','offer.sku','offer.unit','offer.quantity','offerPrice(offer)','priceBasis(offer)'):
        assert field in section
    assert 'value == null || value === "" ? "—" : value' in section
    assert 'normalized_name' not in section
    assert 'fetch(' not in section
    assert 'innerHTML' not in script
    assert 'node.textContent = String(text)' in script
    assert 'net: "Без НДС", gross: "С НДС"' in script
    assert 'База НДС неизвестна' in script


@pytest.mark.parametrize('kind', ['exact_sku','exact_name','fuzzy'])
def test_excel_review_info_for_five_offers(kind):
    result = sample(5)
    group = result.matched_items[0]
    group.match_type = kind
    group.offers[0].raw_name = '=1+1'
    group.offers[1].raw_name = group.offers[1].sku = group.offers[1].unit = group.offers[1].quantity = None
    group.offers[2].sku = 'A'*80
    with build_comparison_workbook(result) as output:
        book = load_workbook(output)
        details = book['Детали']
        assert details.max_row == 6
        assert details['J1'].value == 'Сходство названий (fuzzy)'
        assert details['J2'].value == (.94 if kind == 'fuzzy' else None)
        assert details['M2'].value == 'Без НДС'
        assert details['E2'].value == '=1+1' and details['E2'].data_type == 's'
        assert details['E3'].value is None and details['G3'].value is None
        assert details['D4'].value == 'A'*80
        assert 'рекомендуется проверить' in details['K2'].value
        assert book['Сравнение'].max_column == 14
        book.close()
