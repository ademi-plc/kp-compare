from io import BytesIO

import pytest
from docx import Document
from fastapi.testclient import TestClient

from app.main import app
from tests.test_docx_parser import table
from tests.test_file_comparison_api import xlsx


def word(vendor: str = 'Supplier B') -> bytes:
    document = Document()
    document.add_paragraph(f'Поставщик: {vendor}')
    document.add_paragraph('Валюта: RUB')
    table(document, [['Артикул', 'Наименование', 'Количество', 'Ед.', 'Цена без НДС'],
                     ['P-001', 'Насос Grundfos 50x20', '1', 'шт', '11900'],
                     ['T-125', 'Труба ПВХ 50 × 20', '1', 'шт', '920']])
    with BytesIO() as stream:
        document.save(stream)
        return stream.getvalue()


def test_parse_docx() -> None:
    with TestClient(app) as client:
        response = client.post('/api/v1/documents/parse', files={'file': ('quote.DOCX', word())})
    assert response.status_code == 200
    body = response.json()
    assert body['vendor_name'] == 'Supplier B' and body['source_file'] == 'quote.DOCX'
    assert body['items'][0]['unit_price_net'] == '11900'


@pytest.mark.parametrize('mixed', [False, True])
def test_docx_comparison(mixed: bool) -> None:
    first = ('a.xlsx', xlsx('Supplier A')) if mixed else ('quote.docx', word('Supplier A'))
    with TestClient(app) as client:
        response = client.post('/api/v1/comparisons/files', files=[('files', first), ('files', ('quote.docx', word()))])
    assert response.status_code == 200
    body = response.json()
    assert len({d['id'] for d in body['documents']}) == 2
    groups = {g['offers'][0]['sku']: g for g in body['matched_items']}
    assert len(groups) == 2
    if mixed:
        assert groups['P-001']['cheapest_vendor_name'] == 'Supplier B'
        assert groups['T-125']['cheapest_vendor_name'] == 'Supplier A'
        assert groups['P-001']['percentage_price_difference'] == '5.04'
        assert groups['T-125']['percentage_price_difference'] == '8.24'
        assert body['unmatched_items'][0]['sku'] == 'ONLY-A'


@pytest.mark.parametrize('endpoint', ['/api/v1/documents/parse', '/api/v1/comparisons/files'])
def test_corrupt_docx(endpoint: str) -> None:
    files = [('file', ('bad.docx', b'bad'))] if endpoint.endswith('parse') else [('files', ('good.docx', word())), ('files', ('bad.docx', b'bad'))]
    with TestClient(app) as client:
        response = client.post(endpoint, files=files)
    assert response.status_code == 422
    assert 'DOCX' in response.json()['detail']
    assert 'Traceback' not in response.text and '/home/' not in response.text
