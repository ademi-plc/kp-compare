from decimal import Decimal
from io import BytesIO

import pytest
from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

from app.comparison.models import ComparisonResult, DocumentSummary, MatchedItem, Offer
from app.exporters.comparison_xlsx import build_comparison_workbook


def sample(count=2):
    documents = [DocumentSummary(id=str(i), source_file=f'{i}.xlsx', vendor_name=f'Поставщик {i}',
                                 currency='RUB', total_net=Decimal('11900'), delivery_terms='До склада')
                 for i in range(count)]
    offers = [Offer(document_id=doc.id, sku='P-1', raw_name='Насос', unit='шт', quantity=Decimal('2'),
                    unit_price_net=Decimal('11900') if i == 0 else Decimal('12500'))
              for i, doc in enumerate(documents)]
    return ComparisonResult(documents=documents, matched_items=[MatchedItem(
        canonical_name='насос', match_type='fuzzy', confidence=.94, offers=offers,
        cheapest_document_id='0', cheapest_vendor_name='Поставщик 0', lowest_unit_price=Decimal('11900'),
        absolute_price_difference=Decimal('600'), percentage_price_difference=Decimal('5.04'),
        warnings=['fuzzy_match_used'])], unmatched_items=[Offer(document_id='0', sku='U-1', raw_name='Фильтр',
        quantity=Decimal('3'), unit_price_net=Decimal('50'), total_net=Decimal('150'))],
        warnings=['document_item_sets_differ'])


def opened(result):
    with build_comparison_workbook(result) as output:
        assert output.tell() == 0
        return load_workbook(BytesIO(output.read()))


def values(workbook):
    return [cell.value for sheet in workbook for row in sheet for cell in row]


@pytest.mark.parametrize('count', [2, 3, 5])
def test_report_content_and_styles(count):
    result = sample(count)
    before = result.model_dump_json()
    book = opened(result)
    assert result.model_dump_json() == before
    assert book.sheetnames == ['Сравнение', 'Поставщики', 'Детали', 'Несопоставленные', 'Предупреждения']
    sheet = book['Сравнение']
    assert sheet.max_column == count + 9
    assert [sheet.cell(7, i).value for i in range(1, 5)] == ['насос', 'P-1', 'шт', 2]
    assert sheet['D7'].data_type == 'n'
    for i in range(count):
        assert f'Поставщик {i}' in sheet.cell(6, 5+i).value
        assert sum(f'Поставщик {i}' in str(cell.value) for cell in sheet[6]) == 1
        assert sheet.cell(7, 5+i).data_type == 'n'
        assert sheet.cell(7, 5+i).value == (11900 if i == 0 else 12500)
        assert sheet.column_dimensions[get_column_letter(5+i)].width == 16
    start = 5 + count
    assert [sheet.cell(7, start+i).value for i in range(5)] == [11900, 'Поставщик 0', 600, 5.04, 'Похожее название (94%)']
    assert sheet.cell(7, start+3).number_format == '0.00'
    assert sheet['E7'].fill.fgColor.rgb == '00EDF6EE'
    assert sheet.freeze_panes == 'E7'
    assert str(sheet.print_title_rows) == '$6:$6'
    assert sheet.page_setup.orientation == 'landscape'
    assert sheet.page_setup.fitToWidth == 1 and sheet.page_setup.fitToHeight == 0
    last = get_column_letter(sheet.max_column)
    assert sheet.auto_filter.ref == f'A6:{last}7'
    assert f'A1:{last}1' in {str(area) for area in sheet.merged_cells.ranges}
    assert all(area.max_row < 6 for area in sheet.merged_cells.ranges)
    for cell in sheet[6]:
        assert cell.font.bold and cell.alignment.wrap_text
        assert cell.alignment.horizontal == cell.alignment.vertical == 'center'
    details = book['Детали']
    assert details.max_row == count + 1
    assert details.freeze_panes == 'A2' and details.auto_filter.ref
    for i in range(count):
        assert [details.cell(i+2, col).value for col in range(2, 11)] == [
            f'Поставщик {i}', f'{i}.xlsx', 'P-1', 'Насос', 'шт', 2,
            11900 if i == 0 else 12500, 'Похожее название (94%)', .94]
        assert details.cell(i+2, 7).data_type == details.cell(i+2, 8).data_type == 'n'
        assert 'рекомендуется проверить' in details.cell(i+2, 11).value
    assert book['Несопоставленные']['D2'].value == 'Фильтр'
    assert book['Несопоставленные']['H2'].value == 150
    assert 'В предложениях различается набор товаров.' in values(book)
    assert 'None' not in values(book)
    book.close()


@pytest.mark.parametrize('payload', ['=1+1', '+SUM(A1:A2)', '-1+1', '@something', '\t=1+1'])
def test_all_untrusted_text_is_not_formula(payload):
    result = sample()
    for doc in result.documents:
        doc.vendor_name = doc.source_file = doc.currency = doc.delivery_terms = doc.payment_terms = payload
    group = result.matched_items[0]
    group.canonical_name = group.cheapest_vendor_name = payload
    for offer in group.offers + result.unmatched_items:
        offer.raw_name = offer.sku = offer.unit = payload
    result.warnings.append(payload)
    book = opened(result)
    assert all(cell.data_type != 'f' for sheet in book for row in sheet for cell in row)
    for address in ['A2', 'B2', 'C2', 'H2', 'I2']:
        assert book['Поставщики'][address].value == payload
        assert book['Поставщики'][address].data_type == 's'
    for address in ['C2', 'D2', 'E2']:
        assert book['Несопоставленные'][address].value == payload
        assert book['Несопоставленные'][address].data_type == 's'
    assert book['Сравнение']['E6'].data_type == 's'
    assert book['Сравнение']['E6'].value.startswith(payload)
    assert book['Сравнение']['B7'].data_type == 's'
    for address in ['B2', 'C2', 'D2', 'E2', 'F2']:
        assert book['Детали'][address].value == payload
        assert book['Детали'][address].data_type == 's'
    assert book['Сравнение']['E7'].data_type == 'n'
    book.close()


@pytest.mark.parametrize('field', ['matched_items', 'unmatched_items'])
def test_empty_items(field):
    result = sample()
    setattr(result, field, [])
    book = opened(result)
    assert book['Сравнение' if field == 'matched_items' else 'Несопоставленные'].max_row == (6 if field == 'matched_items' else 1)
    book.close()


def test_missing_offer_no_winner_unknown_currency_and_orphan_unmatched():
    result = sample()
    result.documents[0].currency = 'XYZ'
    group = result.matched_items[0]
    group.offers.pop()
    group.cheapest_document_id = group.cheapest_vendor_name = None
    group.lowest_unit_price = group.absolute_price_difference = group.percentage_price_difference = None
    result.unmatched_items.append(Offer(document_id='orphan', raw_name='Не потерять'))
    book = opened(result)
    assert 'XYZ' in book['Сравнение']['E6'].value
    assert book['Сравнение']['F7'].value is None
    assert book['Сравнение']['H7'].value is None
    assert book['Несопоставленные']['B3'].value == 'orphan'
    assert book['Несопоставленные']['D3'].value == 'Не потерять'
    book.close()


@pytest.mark.parametrize('price', ['1E+400', '1E-400', '1234567890123456.78'])
def test_values_outside_excel_precision_preserved_as_text(price):
    result = sample()
    result.matched_items[0].offers[0].unit_price_net = Decimal(price)
    book = opened(result)
    assert book['Сравнение']['E7'].value == str(Decimal(price))
    assert book['Сравнение']['E7'].data_type == 's'
    book.close()


def test_no_warnings_and_safe_control_characters():
    result = sample()
    result.warnings = result.matched_items[0].warnings = []
    result.documents[0].delivery_terms = 'Склад\x00 покупателя'
    book = opened(result)
    assert len(book.sheetnames) == 4
    assert book['Поставщики']['H2'].value == 'Склад покупателя'
    book.close()


@pytest.mark.parametrize(('match_type', 'label'), [('exact_sku', 'По артикулу'), ('exact_name', 'По названию')])
def test_supplied_decision_is_not_recalculated(match_type, label):
    result = sample()
    group = result.matched_items[0]
    group.match_type = match_type
    group.cheapest_document_id = '1'
    group.cheapest_vendor_name = 'Решение backend'
    group.lowest_unit_price = Decimal('123')
    book = opened(result)
    sheet = book['Сравнение']
    assert sheet['K7'].value == label
    assert sheet['G7'].value == 123
    assert sheet['H7'].value == 'Решение backend'
    assert sheet['F7'].fill.fgColor.rgb == '00EDF6EE'
    assert sheet['E7'].fill.patternType is None
    book.close()


@pytest.mark.parametrize(('field', 'column', 'detail_column', 'other'), [
    ('sku', 2, 4, 'OTHER'), ('unit', 3, 6, 'кг'), ('quantity', 4, 7, Decimal('3')),
])
@pytest.mark.parametrize('missing', [False, True])
def test_common_fields_do_not_hide_conflicts_or_missing(field, column, detail_column, other, missing):
    result = sample()
    original = getattr(result.matched_items[0].offers[0], field)
    setattr(result.matched_items[0].offers[1], field, None if missing else other)
    book = opened(result)
    assert book['Сравнение'].cell(7, column).value == (original if missing else 'различаются')
    assert book['Детали'].cell(2, detail_column).value == original
    assert book['Детали'].cell(3, detail_column).value == (None if missing else other)
    book.close()


def test_all_common_fields_missing_and_empty_details():
    result = sample()
    for offer in result.matched_items[0].offers:
        offer.sku = offer.unit = offer.quantity = None
    book = opened(result)
    assert all(book['Сравнение'].cell(7, col).value is None for col in (2, 3, 4))
    book.close()
    result.matched_items = []
    book = opened(result)
    assert book['Детали'].max_row == 1
    book.close()
