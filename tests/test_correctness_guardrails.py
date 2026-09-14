from decimal import Decimal
from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook
from docx import Document

from app.normalization.numbers import parse_decimal, parse_percentage
from app.comparison.engine import compare_documents
from app.domain.models import QuoteDocument, QuoteItem
from app.parsers.xlsx import XlsxParser
from app.parsers.docx import DocxParser
from app.exporters.comparison_xlsx import build_comparison_workbook, WARNING_TEXT


@pytest.mark.parametrize('text', ['от 100', 'до 100', 'примерно 100', '~100', '100-120', '10%',
                                   'скидка 10%', '100 за упаковку', '(100)', 'USD 100 RUB', 'abc100'])
def test_uncertain_money_is_not_exact(text):
    assert parse_decimal(text) is None


@pytest.mark.parametrize(('text', 'expected'), [('−100', '-100'), ('-100', '-100'),
    ("12'500", '12500'), ('12,500.50', '12500.50'), ('₽ 12 500', '12500'),
    ('12 500 RUB', '12500'), ('12 500 руб.', '12500')])
def test_money_wrappers_and_sign(text, expected):
    assert parse_decimal(text) == Decimal(expected)


def test_percent_has_separate_strict_parser():
    assert parse_percentage('20 %') == 20
    assert parse_percentage('скидка 10%') is None


def compare(left, right):
    return compare_documents([QuoteDocument(id=str(i), source_file=f'{i}.xlsx', vendor_name=str(i), currency='RUB',
        items=[QuoteItem(unit='шт', quantity=1, **item)]) for i, item in enumerate((left, right))])


@pytest.mark.parametrize(('a', 'b'), [('Насос модель X', 'Насос модель Y'), ('Насос 50x20', 'Насос 80x40'), ('Кран DN25', 'Кран DN32'), ('Болт M8x20', 'Болт M8x30')])
def test_same_sku_conflicts_preserved(a,b):
    result = compare(dict(sku='001', raw_name=a, unit_price_net=100), dict(sku='001', raw_name=b, unit_price_net=125))
    assert not result.matched_items
    assert len(result.unmatched_items) == 2
    assert 'exact_sku_spec_conflict' in result.warnings
    assert result.cheapest_total_document_id is None


def test_exact_name_checks_raw_specifications():
    result = compare(dict(sku='A', raw_name='Насос DN25', normalized_name='насос', unit_price_net=100),
                     dict(sku='B', raw_name='Насос DN32', normalized_name='насос', unit_price_net=125))
    assert not result.matched_items and len(result.unmatched_items) == 2
    assert 'exact_name_spec_conflict' in result.warnings


@pytest.mark.parametrize('same_sku', [False, True])
def test_compatible_exact_matches(same_sku):
    result = compare(dict(sku='A', raw_name='Насос DN25', unit_price_net=100),
                     dict(sku='A' if same_sku else 'B', raw_name='Насос DN25', unit_price_net=125))
    assert result.matched_items[0].match_type == ('exact_sku' if same_sku else 'exact_name')
    assert result.matched_items[0].cheapest_document_id == '0'


@pytest.mark.parametrize(('left', 'right', 'warning'), [('net', 'net', None), ('gross', 'gross', None),
    ('net','gross','price_basis_mismatch'), ('unknown','net','price_basis_unknown'), ('unknown','unknown','price_basis_unknown')])
def test_price_basis_comparison_and_export(left,right,warning):
    result = compare(dict(raw_name='Товар', unit_price=100, price_basis=left), dict(raw_name='Товар', unit_price=125, price_basis=right))
    group = result.matched_items[0]
    if warning:
        assert warning in result.warnings and group.cheapest_document_id is None
        assert group.lowest_unit_price is None
    else:
        assert group.cheapest_document_id == '0' and group.percentage_price_difference == Decimal('25.00')
    with build_comparison_workbook(result) as output:
        book = load_workbook(output)
        assert book['Сравнение']['E7'].value == 100 and book['Сравнение']['E7'].data_type == 'n'
        assert (book['Сравнение']['E7'].fill.patternType is None) == bool(warning)
        if warning:
            assert WARNING_TEXT[warning] in [c.value for row in book['Предупреждения'] for c in row]
        book.close()


@pytest.mark.parametrize('format', ['xlsx', 'docx'])
@pytest.mark.parametrize(('header', 'basis'), [('Цена', 'unknown'), ('Цена без НДС', 'net'), ('Цена с НДС', 'gross')])
def test_parser_preserves_price_basis(tmp_path, format, header, basis):
    rows = [['Наименование', 'Количество', 'Ед.', header], ['Насос', 1, 'шт', 120]]
    path = tmp_path / f'quote.{format}'
    if format == 'xlsx':
        book=Workbook()
        for row in rows: book.active.append(row)
        book.save(path);book.close()
        parsed = XlsxParser().parse(path)
    else:
        book=Document(); table=book.add_table(rows=2, cols=4)
        for i,row in enumerate(rows):
            for j,value in enumerate(row):table.cell(i,j).text=str(value)
        book.save(path)
        parsed = DocxParser().parse(path)
    item, = parsed.items
    assert item.display_price == 120 and item.effective_price_basis == basis
    assert item.unit_price_net == (120 if basis == 'net' else None)


def test_new_warnings_have_ui_and_export_translations():
    script = Path('app/web/static/app.js').read_text()
    for warning in ('price_basis_unknown', 'price_basis_mismatch', 'exact_sku_spec_conflict', 'exact_name_spec_conflict'):
        assert warning in script and WARNING_TEXT[warning] in script


@pytest.mark.parametrize(('header', 'basis'), [('Price', 'unknown'), ('Net price', 'net'), ('Gross price', 'gross')])
def test_pdf_price_basis(tmp_path, header, basis):
    import pymupdf
    from app.parsers.pdf import PdfParser
    path = tmp_path / 'quote.pdf'
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        for y, row in [(40, ['Description', 'Qty', 'Unit', header]), (65, ['Pump', '1', 'pcs', '120'])]:
            for x, text in zip([40, 200, 270, 370], row):
                page.insert_text((x, y), text)
        pdf.save(path)
    item, = PdfParser().parse(path).items
    assert item.display_price == 120 and item.effective_price_basis == basis


def test_model_conflict_cannot_be_hidden_by_normalized_name():
    result = compare(dict(raw_name='Насос модель X', normalized_name='насос', unit_price_net=100),
                     dict(raw_name='Насос модель Y', normalized_name='насос', unit_price_net=125))
    assert not result.matched_items and 'exact_name_spec_conflict' in result.warnings


def test_basis_warning_not_hidden_by_currency_warning():
    docs = [QuoteDocument(id=str(i), source_file='a', items=[QuoteItem(raw_name='Pump', unit='pcs', unit_price=100)]) for i in range(2)]
    result = compare_documents(docs)
    assert {'currency_missing', 'price_basis_unknown'} <= set(result.warnings)
