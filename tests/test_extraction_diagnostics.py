from io import BytesIO
from pathlib import Path

import pymupdf
import pytest
from docx import Document
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook

from app.main import app
from app.domain.models import ExtractionDiagnostics, QuoteItem
from app.parsers.xlsx import XlsxParser
from app.parsers.docx import DocxParser
from app.parsers.pdf import PdfParser, PdfTextUnavailableError
from app.exporters.comparison_xlsx import WARNING_TEXT


@pytest.mark.parametrize(('items', 'priced', 'codes'), [
    ([], 0, ['no_items_extracted']),
    ([QuoteItem(unit_price_net=0), QuoteItem(unit_price=120, price_basis='gross')], 2, []),
    ([QuoteItem(unit_price=100), QuoteItem()], 1, ['some_items_missing_unit_price']),
])
def test_factual_counts(items, priced, codes):
    d = ExtractionDiagnostics.from_items('xlsx', items)
    assert d.items_extracted == len(items)
    assert d.items_with_unit_price == priced
    assert d.items_without_unit_price == len(items)-priced
    assert d.warning_codes == codes
    assert set(d.model_dump()) == {'source_format', 'items_extracted', 'items_with_unit_price',
        'items_without_unit_price', 'warning_codes', 'sheets_scanned', 'pages_total', 'pages_with_text', 'tables_seen'}


def test_visible_sheets_only(tmp_path):
    book = Workbook()
    for sheet in (book.active, book.create_sheet('Second')):
        sheet.append(['Наименование', 'Количество', 'Цена'])
        sheet.append(['Товар', 1, 100])
    hidden = book.create_sheet('Hidden'); hidden.sheet_state = 'hidden'
    path = tmp_path/'quote.xlsx';book.save(path);book.close()
    d = XlsxParser().parse(path).diagnostics
    assert d.sheets_scanned == 2 and d.items_extracted == d.items_with_unit_price == 2
    assert not d.warning_codes


@pytest.mark.parametrize('with_items', [False, True])
def test_docx_tables_are_not_assumed_product_tables(tmp_path, with_items):
    doc=Document(); table=doc.add_table(rows=2,cols=3)
    rows = [['Наименование', 'Количество', 'Цена'], ['Товар', '1', '100']] if with_items else [['Компания:', 'Пример', ''], ['Контакт', 'Иван', '']]
    for i,row in enumerate(rows):
        for j,value in enumerate(row):table.cell(i,j).text=value
    path=tmp_path/'quote.docx';doc.save(path)
    d=DocxParser().parse(path).diagnostics
    assert d.tables_seen == 1
    assert d.items_extracted == int(with_items)
    assert d.warning_codes == ([] if with_items else ['no_items_extracted'])


@pytest.mark.parametrize('mode', ['text', 'mixed_blank', 'mixed_image', 'image_only'])
def test_pdf_page_metrics(tmp_path, mode):
    path=tmp_path/'quote.pdf'
    with pymupdf.open() as pdf:
        for i in range(2):
            page=pdf.new_page()
            if mode == 'text' or (i==0 and mode != 'image_only'):
                page.insert_text((40,40), 'Readable text')
            elif mode in ('mixed_image','image_only'):
                pix=pymupdf.Pixmap(pymupdf.csRGB,(0,0,20,20));pix.clear_with(200)
                page.insert_image(pymupdf.Rect(40,40,100,100),pixmap=pix)
        pdf.save(path)
    if mode=='image_only':
        with pytest.raises(PdfTextUnavailableError):PdfParser().parse(path)
        return
    d=PdfParser().parse(path).diagnostics
    assert d.pages_total == 2
    assert d.pages_with_text == (2 if mode=='text' else 1)
    assert ('pdf_pages_without_text' in d.warning_codes) == (mode!='text')


def workbook_bytes(empty=False):
    book=Workbook();book.active.append(['Наименование','Количество','Цена без НДС'])
    if not empty:
        book.active.append(['Товар',1,100]);book.active.append(['Другой',1,None])
    stream=BytesIO();book.save(stream);book.close();return stream.getvalue()


def test_parse_comparison_export_flow():
    with TestClient(app) as client:
        parsed=client.post('/api/v1/documents/parse',files={'file':('a.xlsx',workbook_bytes())})
        assert parsed.status_code==200
        d=parsed.json()['diagnostics']
        assert (d['items_extracted'],d['items_with_unit_price'],d['items_without_unit_price'])==(2,1,1)
        compared=client.post('/api/v1/comparisons/files',files=[('files',('a.xlsx',workbook_bytes())),('files',('b.xlsx',workbook_bytes(True)))])
        assert compared.status_code==200
        result=compared.json()
        assert result['documents'][0]['diagnostics']==d
        assert result['documents'][1]['diagnostics']['warning_codes']==['no_items_extracted']
        assert result['cheapest_total_document_id'] is None
        assert not result['matched_items']
        assert 'no_items_extracted' not in result['warnings']
        response=client.post('/api/v1/comparisons/export.xlsx',json=result)
        assert response.status_code==200
        book=load_workbook(BytesIO(response.content))
        suppliers=book['Поставщики']
        assert [suppliers.cell(2,i).value for i in (10,11,12,13,14)]==['xlsx',2,1,1,'Требуется проверка']
        assert suppliers.cell(3,14).value=='Позиции не найдены'
        assert suppliers.cell(3,15).value==WARNING_TEXT['no_items_extracted']
        assert book['Сравнение'].max_column==11 and book['Сравнение'].freeze_panes=='E7'
        book.close()


def test_ui_diagnostics_and_translations():
    script=Path('app/web/static/app.js').read_text()
    for text in ('renderDiagnostics(doc, card)', 'Позиции не найдены', 'Требуется проверка', 'Обработано',
                 'd.items_extracted', 'd.items_with_unit_price', 'd.items_without_unit_price', 'd.pages_with_text'):
        assert text in script
    for code in ('no_items_extracted','some_items_missing_unit_price','pdf_pages_without_text',
                 'price_basis_unknown','price_basis_mismatch','exact_sku_spec_conflict','exact_name_spec_conflict'):
        assert WARNING_TEXT[code] in script
    assert 'innerHTML' not in script


def test_all_formats_survive_actual_file_comparison():
    from tests.test_file_comparison_api import xlsx
    from tests.test_docx_api import word
    from tests.test_pdf_parser import pdf
    with TestClient(app) as client:
        response = client.post('/api/v1/comparisons/files', files=[
            ('files', ('a.xlsx', xlsx('Supplier A'))),
            ('files', ('b.docx', word())), ('files', ('c.pdf', pdf()))])
    assert response.status_code == 200
    for doc, format, count in zip(response.json()['documents'], ['xlsx','docx','pdf'], [3,2,2]):
        d = doc['diagnostics']
        assert d['source_format'] == format
        assert d['items_extracted'] == d['items_with_unit_price'] == count
        assert d['items_without_unit_price'] == 0


def test_unknown_basis_still_counts_extracted_prices():
    book = Workbook(); sheet = book.active
    sheet.append(['Наименование', 'Количество', 'Ед.', 'Цена'])
    sheet.append(['Валюта: RUB'])
    sheet.append(['Наименование', 'Количество', 'Ед.', 'Цена'])
    for name in ('A','B','C'): sheet.append([name,1,'шт',100])
    stream=BytesIO(); book.save(stream);book.close()
    with TestClient(app) as client:
        r=client.post('/api/v1/comparisons/files',files=[('files',(f'{i}.xlsx',stream.getvalue())) for i in range(2)])
    assert r.status_code==200
    for doc in r.json()['documents']:
        assert doc['diagnostics']['items_with_unit_price']==3
        assert doc['diagnostics']['items_without_unit_price']==0
    assert 'price_basis_unknown' in r.json()['warnings']
    assert all(g['cheapest_document_id'] is None for g in r.json()['matched_items'])


def test_all_export_warning_mappings_exist_in_served_js():
    import re
    with TestClient(app) as client:
        script=client.get('/static/app.js').text
    mapped=set(re.findall(r'^    ([a-z_]+): "',script,re.M))
    assert set(WARNING_TEXT) <= mapped
