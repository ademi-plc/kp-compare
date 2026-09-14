from datetime import date
from pathlib import Path

import pymupdf
import pytest

from app.parsers.pdf import PdfParser, PdfParseError, PdfTextUnavailableError


def pdf(*, ruled: bool = True, pages: int = 1, blank: bool = False, vendor: str = 'Supplier B', table: bool = True) -> bytes:
    with pymupdf.open() as document:
        font = pymupdf.Font('cjk')
        for number in range(pages):
            page = document.new_page(width=750, height=800)
            page.insert_font(fontname='testfont', fontbuffer=font.buffer)
            def write(x: float, y: float, text: str) -> None:
                page.insert_text((x, y), text, fontname='testfont', fontsize=9)
            if blank:
                continue
            for i, text in enumerate([f'Поставщик: {vendor}', 'КП №: ABC-777', 'Дата: 13/09/2026', 'Валюта: RUB']):
                write(40, 35 + i * 18, text)
            if table:
                xs = [40, 110, 360, 420, 470, 550, 640, 710]
                rows = [['Артикул', 'Наименование', 'Кол-во', 'Ед.', 'Цена без НДС', 'Сумма', 'НДС'],
                        ['P-001', 'Насос Grundfos 50x20', '1', 'шт', '11900', '11900', '20%'],
                        ['T-125', 'Труба ПВХ 50 × 20', '1', 'шт', '920', '920', '20%'],
                        ['Итого', '', '', '', '', '12820', '']]
                for r, row in enumerate(rows):
                    for x, text in zip(xs, row):
                        write(x + 4, 135 + r * 25, text)
                if ruled:
                    for x in xs:
                        page.draw_line((x, 120), (x, 220))
                    for y in range(120, 221, 25):
                        page.draw_line((40, y), (710, y))
            for i, text in enumerate(['Итого без НДС: 12820', 'НДС: 2564', 'Итого с НДС: 15384',
                                      'Стоимость доставки: 500', 'Условия оплаты: 50% предоплата',
                                      'Условия поставки: DDP Москва', 'Срок доставки: 7 дней', 'Гарантия: 12 месяцев']):
                write(40, 260 + i * 18, text)
        return document.tobytes()


@pytest.mark.parametrize('ruled', [True, False])
def test_pdf_quote(tmp_path: Path, ruled: bool) -> None:
    path = tmp_path / 'quote.pdf'
    path.write_bytes(pdf(ruled=ruled))
    doc = PdfParser().parse(path)
    assert doc.vendor_name == 'Supplier B' and doc.quote_number == 'ABC-777'
    assert doc.quote_date == date(2026, 9, 13) and doc.currency == 'RUB'
    assert len(doc.items) == 2
    pump, pipe = doc.items
    assert pump.sku == 'P-001' and pump.raw_name == 'Насос Grundfos 50x20'
    assert pipe.normalized_name == 'труба пвх 50x20'
    assert pump.quantity == 1 and pump.unit == 'шт'
    assert pump.unit_price_net == pump.total_net == 11900 and pump.vat_rate == 20
    assert (doc.total_net, doc.vat_amount, doc.total_gross, doc.delivery_cost) == (12820, 2564, 15384, 500)
    assert doc.payment_terms == '50% предоплата' and doc.delivery_terms == 'DDP Москва'
    assert doc.lead_time_days == 7 and doc.warranty == '12 месяцев'
    assert '[Page 1]' in doc.raw_text and 'Насос' in doc.raw_text


def test_multiple_pages(tmp_path: Path) -> None:
    path = tmp_path / 'multi.pdf'
    path.write_bytes(pdf(pages=2))
    doc = PdfParser().parse(path)
    assert len(doc.items) == 4
    assert doc.raw_text.index('[Page 1]') < doc.raw_text.index('[Page 2]')


def test_no_table(tmp_path: Path) -> None:
    path = tmp_path / 'text.pdf'
    path.write_bytes(pdf(table=False))
    assert PdfParser().parse(path).items == []


@pytest.mark.parametrize('content', [b'', b'not PDF', b'%PDF-1.7 broken'])
def test_malformed(tmp_path: Path, content: bytes) -> None:
    path = tmp_path / 'bad.pdf'
    path.write_bytes(content)
    with pytest.raises(PdfParseError):
        PdfParser().parse(path)


@pytest.mark.parametrize('image_only', [False, True])
def test_no_text_layer(tmp_path: Path, image_only: bool) -> None:
    path = tmp_path / 'scan.pdf'
    with pymupdf.open(stream=pdf(blank=True), filetype='pdf') as document:
        if image_only:
            pixmap = pymupdf.Pixmap(pymupdf.csRGB, (0, 0, 20, 20))
            pixmap.clear_with(200)
            document[0].insert_image(pymupdf.Rect(40, 40, 200, 200), pixmap=pixmap)
        document.save(path)
    with pytest.raises(PdfTextUnavailableError, match='OCR'):
        PdfParser().parse(path)


def test_continuation_without_header_and_unknown_values(tmp_path: Path) -> None:
    path = tmp_path / 'continued.pdf'
    with pymupdf.open() as document:
        for page_number in range(2):
            page = document.new_page()
            if page_number == 0:
                for x, text in [(40, 'SKU'), (150, 'Description'), (350, 'Qty')]:
                    page.insert_text((x, 40), text)
            for x, text in [(40, 'A-1'), (150, 'Pump'), (350, '2')]:
                page.insert_text((x, 65 if page_number == 0 else 40), text)
        document.save(path)
    doc = PdfParser().parse(path)
    assert len(doc.items) == 2
    assert all(item.unit_price_net is None and item.total_net is None for item in doc.items)
    assert doc.currency is None and doc.vendor_name is None


def test_neighboring_metadata_and_no_random_company(tmp_path: Path) -> None:
    path = tmp_path / 'metadata.pdf'
    with pymupdf.open() as document:
        page = document.new_page()
        font = pymupdf.Font('cjk')
        page.insert_font(fontname='testfont', fontbuffer=font.buffer)
        for i, text in enumerate(['Поставщик:', 'ООО Альфа', 'КП №', 'ABC-777', 'Срок поставки: 2-3 недели', 'Банк ООО Другой']):
            page.insert_text((40, 40 + 20 * i), text, fontname='testfont', fontsize=9)
        document.save(path)
    doc = PdfParser().parse(path)
    assert doc.vendor_name == 'ООО Альфа' and doc.quote_number == 'ABC-777'
    assert doc.lead_time_days is None and doc.items == []


def test_ambiguous_columns_do_not_create_items(tmp_path: Path) -> None:
    path = tmp_path / 'ambiguous.pdf'
    with pymupdf.open() as document:
        page = document.new_page()
        for x, text in [(40, 'Description'), (180, 'Description'), (350, 'Qty')]:
            page.insert_text((x, 40), text)
        for x, text in [(40, 'Pump'), (180, 'Other'), (350, '2')]:
            page.insert_text((x, 65), text)
        document.save(path)
    assert PdfParser().parse(path).items == []
