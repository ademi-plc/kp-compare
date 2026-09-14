from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from docx import Document

from app.parsers.docx import DocxParseError, DocxParser
from app.services.document_service import DocumentService


def table(document, rows):
    result = document.add_table(rows=0, cols=len(rows[0]))
    for values in rows:
        cells = result.add_row().cells
        for cell, value in zip(cells, values):
            cell.text = str(value)
    return result


def parse(document, tmp_path: Path):
    path = tmp_path / "quote.docx"
    document.save(path)
    return DocxParser().parse(path)


def test_complete_quote(tmp_path: Path) -> None:
    document = Document()
    for text in ['Поставщик: ООО Ромашка', 'КП №: 123-45', 'Дата: 13.09.2026', 'Валюта: RUB']:
        document.add_paragraph(text)
    table(document, [
        ['Артикул', 'Наименование', 'Кол-во', 'Ед.', 'Цена без НДС', 'Сумма', 'НДС'],
        ['A', 'Труба ПВХ 50х20', '2', 'шт', '12 500,00', '25000', '20%'],
        ['Итого', '', '', '', '', '25000', ''],
        ['Подпись', '', '', '', '', '', ''],
    ])
    for text in ['Условия оплаты: 50% предоплата', 'Срок поставки: 10 календарных дней',
                 'Условия поставки: DDP Москва', 'Гарантия: 12 месяцев',
                 'Итого без НДС: 25000', 'НДС: 5000', 'Итого с НДС: 30000', 'Стоимость доставки: 500']:
        document.add_paragraph(text)
    doc = parse(document, tmp_path)
    assert doc.vendor_name == 'ООО Ромашка' and doc.quote_number == '123-45'
    assert doc.quote_date == date(2026, 9, 13) and doc.currency == 'RUB'
    item, = doc.items
    assert item.model_dump() == dict(sku='A', raw_name='Труба ПВХ 50х20', normalized_name='труба пвх 50x20',
                                    quantity=Decimal(2), unit='шт', unit_price_net=Decimal(12500), unit_price=None, price_basis="net", total_net=Decimal(25000), vat_rate=Decimal(20))
    assert (doc.total_net, doc.vat_amount, doc.total_gross, doc.delivery_cost) == (25000, 5000, 30000, 500)
    assert doc.payment_terms == '50% предоплата' and doc.delivery_terms == 'DDP Москва'
    assert doc.lead_time_days == 10 and doc.warranty == '12 месяцев'
    assert doc.raw_text.index('Поставщик') < doc.raw_text.index('Артикул') < doc.raw_text.index('Условия оплаты')
    assert 'A | Труба ПВХ 50х20' in doc.raw_text
    assert doc.source_file == 'quote.docx'
    assert DocumentService().parse_document(tmp_path / 'quote.docx').items == doc.items


@pytest.mark.parametrize('value', ['13.09.2026', '13/09/2026', '2026-09-13'])
def test_neighboring_paragraphs_and_date(tmp_path: Path, value: str) -> None:
    document = Document()
    for text in ['Организация:', 'ООО Альфа', 'Коммерческое предложение №', 'ABC-777', 'Дата:', value,
                 'Гарантийный срок:', '12 месяцев']:
        document.add_paragraph(text)
    doc = parse(document, tmp_path)
    assert doc.vendor_name == 'ООО Альфа' and doc.quote_number == 'ABC-777'
    assert doc.quote_date == date(2026, 9, 13) and doc.warranty == '12 месяцев'


def test_metadata_tables_and_multiple_product_tables(tmp_path: Path) -> None:
    document = Document()
    table(document, [['Компания:', 'ООО ТехСнаб'], ['Условия доставки:', 'DDP Москва'], ['Итого с НДС', '125 000,00 руб.']])
    for _ in range(2):
        t = table(document, [['Коммерческое предложение', ''], ['SKU', 'Description'], ['A', 'Насос'], ['SKU', 'Description'], ['B', 'Труба']])
        t.rows[0].cells[0].merge(t.rows[0].cells[1])
    doc = parse(document, tmp_path)
    assert doc.vendor_name == 'ООО ТехСнаб' and doc.total_gross == 125000
    assert doc.currency == 'RUB' and len(doc.items) == 4
    assert doc.items[0].quantity is None and doc.items[0].total_net is None


@pytest.mark.parametrize('text', ['', 'Случайное ООО Банк\n13.09.2026', 'Реквизиты'])
def test_no_table_and_unknowns(tmp_path: Path, text: str) -> None:
    document = Document()
    document.add_paragraph(text)
    doc = parse(document, tmp_path)
    assert doc.items == [] and doc.vendor_name is None and doc.quote_date is None


@pytest.mark.parametrize('duration', ['2-3 недели', 'до конца месяца', 'по согласованию'])
def test_unknown_duration(tmp_path: Path, duration: str) -> None:
    document = Document()
    document.add_paragraph(f'Срок доставки: {duration}')
    doc = parse(document, tmp_path)
    assert doc.lead_time_days is None and doc.delivery_terms == duration


def test_no_guessing_or_calculations(tmp_path: Path) -> None:
    document = Document()
    document.add_paragraph('Поставщик:')
    document.add_paragraph('Дата: 13.09.2026')
    document.add_paragraph('НДС: 20%')
    table(document, [['Наименование', 'Количество', 'Цена'], ['Товар', '2', '100']])
    doc = parse(document, tmp_path)
    assert doc.vendor_name is None and doc.vat_amount is None
    assert doc.items[0].total_net is None


@pytest.mark.parametrize('content', [b'', b'bad', b'PK\x03\x04bad'])
def test_malformed(tmp_path: Path, content: bytes) -> None:
    path = tmp_path / 'bad.docx'
    path.write_bytes(content)
    with pytest.raises(DocxParseError, match='Не удалось прочитать DOCX') as exc:
        DocxParser().parse(path)
    assert exc.value.__cause__ is not None


def test_delivery_text_is_not_another_label(tmp_path: Path) -> None:
    document = Document()
    table(document, [['Условия поставки:', 'Доставка до склада покупателя']])
    document.add_paragraph('Срок доставки: 7 дней')
    doc = parse(document, tmp_path)
    assert doc.delivery_terms == 'Доставка до склада покупателя'
    assert doc.lead_time_days == 7


def test_vertical_merge_does_not_repeat_product(tmp_path: Path) -> None:
    document = Document()
    t = table(document, [['Description', 'Qty'], ['Pump', '1'], ['', '']])
    for col in range(2):
        t.cell(1, col).merge(t.cell(2, col))
    doc = parse(document, tmp_path)
    assert len(doc.items) == 1


def test_ambiguous_headers_and_metadata(tmp_path: Path) -> None:
    document = Document()
    document.add_paragraph('Компания: A')
    document.add_paragraph('Компания: B')
    table(document, [['Description', 'Qty', 'Price', 'Price'], ['Pump', '1', '10', '20']])
    doc = parse(document, tmp_path)
    assert doc.vendor_name is None
    assert doc.items[0].unit_price_net is None


def test_malformed_xml(tmp_path: Path) -> None:
    from zipfile import ZipFile

    path = tmp_path / 'xml.docx'
    with ZipFile(path, 'w') as archive:
        archive.writestr('[Content_Types].xml', '<broken>')
    with pytest.raises(DocxParseError):
        DocxParser().parse(path)
