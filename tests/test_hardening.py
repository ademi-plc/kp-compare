from decimal import Decimal
from pathlib import Path

import pytest
from docx import Document
from openpyxl import Workbook
import pymupdf

from app.normalization.numbers import parse_decimal, parse_percentage
from app.normalization.text import normalize_product_name
from app.comparison.engine import compare_documents
from app.parsers.xlsx import XlsxParser
from app.parsers.docx import DocxParser
from app.parsers.pdf import PdfParser
from tests.test_comparison_engine import document
from tests.test_docx_parser import table


@pytest.mark.parametrize('value', ['12 34,56', '1,2.34', '1.2,34', '1 23 456,78', True, False, '1e3'])
def test_invalid_number_not_silently_reinterpreted(value) -> None:
    assert parse_decimal(value) is None


@pytest.mark.parametrize('value', ["12'500", "12'500,00", '12\u00a0500', '12\u202f500', '12.500,00', '12,500.00',
                                    '12 500.00', '₽ 12 500', '12 500 ₽', 'RUB 12 500', '12 500 руб', '12 500 руб.'])
def test_money_formats(value: str) -> None:
    assert parse_decimal(value) == Decimal(12500)


@pytest.mark.parametrize('value', ['1,234', '1.234', "12'50", '1 2 3'])
def test_ambiguous_numbers_remain_unknown(value: str) -> None:
    assert parse_decimal(value) is None


@pytest.mark.parametrize('value', ['20%', '20 %', '20,0 %'])
def test_percent_formats(value: str) -> None:
    assert parse_percentage(value) == 20


@pytest.mark.parametrize(('value', 'expected'), [('ПВХ', 'пвх'), ('Хомут', 'хомут'), ('Холодильник', 'холодильник'),
    ('М8х20', 'м8x20'), ('M8x20', 'm8x20'), ('DN25', 'dn25'), ('DN 25', 'dn 25'), ('G1/2', 'g1/2'),
    ('1/2"', '1/2"'), ('ГОСТ 123-45', 'гост 123-45')])
def test_technical_names_preserved(value: str, expected: str) -> None:
    assert normalize_product_name(value) == expected


def test_xlsx_conflicting_duration(tmp_path: Path) -> None:
    wb = Workbook()
    wb.active.append(['Срок поставки: 7 дней'])
    wb.active.append(['Срок поставки: по согласованию'])
    path = tmp_path / 'duration.xlsx'
    wb.save(path)
    wb.close()
    assert XlsxParser().parse(path).lead_time_days is None


def test_large_finite_price_ratio() -> None:
    a, b = document('a'), document('b')
    a.items[0].unit_price_net = Decimal('1e-30')
    b.items[0].unit_price_net = Decimal('1')
    group, = compare_documents([a, b]).matched_items
    assert group.percentage_price_difference == Decimal('99999999999999999999999999999900.00')


@pytest.mark.parametrize('format', ['xlsx', 'docx', 'pdf'])
def test_prefix_currency_total(tmp_path: Path, format: str) -> None:
    path = tmp_path / f'total.{format}'
    text = 'Итого с НДС: RUB 12 500'
    if format == 'xlsx':
        wb = Workbook(); wb.active.append([text]); wb.save(path); wb.close()
        parser = XlsxParser()
    elif format == 'docx':
        doc = Document(); doc.add_paragraph(text); doc.save(path)
        parser = DocxParser()
    else:
        with pymupdf.open() as doc:
            page = doc.new_page()
            page.insert_font(fontname='test', fontbuffer=pymupdf.Font('cjk').buffer)
            page.insert_text((40, 40), text, fontname='test', fontsize=10)
            doc.save(path)
        parser = PdfParser()
    assert parser.parse(path).total_gross == 12500


@pytest.mark.parametrize(('a_name', 'b_name'), [('Насос Grundfos DN25 220V', 'Насос Grundfos DN32 220V'),
    ('Кабель ВВГ 3x1.5', 'Кабель ВВГ 3x2.5'), ('Болт М8x20', 'Болт М8x30'), ('Труба ПВХ 50x20', 'Труба ПВХ 50x25')])
def test_adversarial_specs(a_name: str, b_name: str) -> None:
    a, b = document('a'), document('b')
    a.items[0].raw_name, b.items[0].raw_name = a_name, b_name
    result = compare_documents([a, b])
    assert result.matched_items == [] and len(result.unmatched_items) == 2


@pytest.mark.parametrize('same_name', [True, False])
def test_duplicate_sku_inventory_is_conserved(same_name: bool) -> None:
    a, b = document('a'), document('b')
    a.items[0].sku = b.items[0].sku = 'SKU-1'
    duplicate = a.items[0].model_copy(deep=True)
    if not same_name:
        duplicate.raw_name = 'Другой товар'
    a.items.append(duplicate)
    result = compare_documents([a, b])
    offers = result.unmatched_items + [o for g in result.matched_items for o in g.offers]
    assert len(offers) == 3
    assert sum(o.document_id == 'a' for o in offers) == 2
    assert all(len({o.document_id for o in g.offers}) == len(g.offers) for g in result.matched_items)
    assert 'ambiguous_exact_candidates' in result.warnings


@pytest.mark.parametrize('currencies', [('RUB','USD'), ('RUB',None), (None,None), ('EUR','USD'), ('RUB','RUB','USD')])
def test_currency_matrix(currencies: tuple) -> None:
    docs = [document(str(i), total_gross=100 + i, currency=currency) for i, currency in enumerate(currencies)]
    result = compare_documents(docs)
    assert result.matched_items[0].cheapest_document_id is None
    assert result.cheapest_total_document_id is None


@pytest.mark.parametrize('format', ['docx', 'pdf'])
def test_other_parsers_conflicting_duration(tmp_path: Path, format: str) -> None:
    path = tmp_path / f'duration.{format}'
    texts = ['Срок поставки: 7 дней', 'Срок поставки: по согласованию']
    if format == 'docx':
        doc = Document()
        for text in texts:
            doc.add_paragraph(text)
        doc.save(path)
        parser = DocxParser()
    else:
        with pymupdf.open() as doc:
            page = doc.new_page()
            page.insert_font(fontname='test', fontbuffer=pymupdf.Font('cjk').buffer)
            for i, text in enumerate(texts):
                page.insert_text((40, 40 + 20 * i), text, fontname='test', fontsize=10)
            doc.save(path)
        parser = PdfParser()
    assert parser.parse(path).lead_time_days is None


def test_xlsx_supplier_footer_is_not_product(tmp_path: Path) -> None:
    wb = Workbook()
    for row in [['Наименование', 'Артикул'], ['Насос', 'P-1'], [], ['Поставщик:', 'ООО Альфа']]:
        wb.active.append(row)
    path = tmp_path / 'footer.xlsx'
    wb.save(path)
    wb.close()
    doc = XlsxParser().parse(path)
    assert [item.raw_name for item in doc.items] == ['Насос']
    assert doc.vendor_name == 'ООО Альфа'


@pytest.mark.parametrize('format', ['xlsx', 'docx', 'pdf'])
def test_requisites_contacts_and_signatures_are_not_products(tmp_path: Path, format: str) -> None:
    rows = [['Банк', 'БИК'], ['ООО Банк', '123456789'], ['Контакт', 'Телефон'], ['Иванов', '79001234567'],
            ['Подпись', 'Дата'], ['Иванов', '13.09.2026']]
    path = tmp_path / f'nonproducts.{format}'
    if format == 'xlsx':
        wb = Workbook()
        for row in rows:
            wb.active.append(row)
        wb.save(path)
        wb.close()
        parser = XlsxParser()
    elif format == 'docx':
        doc = Document()
        table(doc, rows)
        doc.save(path)
        parser = DocxParser()
    else:
        with pymupdf.open() as doc:
            page = doc.new_page()
            page.insert_font(fontname='test', fontbuffer=pymupdf.Font('cjk').buffer)
            for i, row in enumerate(rows):
                for x, text in zip((40, 260), row):
                    page.insert_text((x, 40 + 20 * i), text, fontname='test', fontsize=10)
            doc.save(path)
        parser = PdfParser()
    result = parser.parse(path)
    assert result.items == [] and result.vendor_name is None and result.quote_number is None


@pytest.mark.parametrize(('unit', 'quantity'), [('кг', 1), ('шт.', 1), ('pcs', 1), ('м', 1), ('meter', 1), ('kg', 1)])
def test_units_not_converted(unit: str, quantity: int) -> None:
    a, b = document('a'), document('b')
    b.items[0].unit, b.items[0].quantity = unit, Decimal(quantity)
    result = compare_documents([a, b])
    assert not result.matched_items and len(result.unmatched_items) == 2
    assert 'exact_name_spec_conflict' in result.warnings


@pytest.mark.parametrize('price', [0, -1])
def test_nonpositive_prices_no_percentage(price: int) -> None:
    group, = compare_documents([document('a', price), document('b')]).matched_items
    assert group.percentage_price_difference is None


def test_net_and_gross_are_not_mixed() -> None:
    result = compare_documents([document('a', total_net=100), document('b', total_gross=120)])
    assert result.cheapest_total_document_id is None


@pytest.mark.parametrize(('value', 'expected'), [('USD 1 250.50', '1250.50'), ('EUR 1 250,50', '1250.50'), ('12 500 RUB', '12500')])
def test_additional_currency_forms(value: str, expected: str) -> None:
    assert parse_decimal(value) == Decimal(expected)


def test_requested_percentage_regression() -> None:
    group, = compare_documents([document('a', 830), document('b', 920)]).matched_items
    assert group.percentage_price_difference == Decimal('10.84')


def test_extreme_ratio_has_stable_warning() -> None:
    a, b = document('a'), document('b')
    a.items[0].unit_price_net = Decimal('1e-20000')
    result = compare_documents([a, b])
    assert result.matched_items[0].percentage_price_difference is None
    assert 'price_difference_out_of_range' in result.warnings
