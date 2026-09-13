import pytest
from fastapi.testclient import TestClient

from app.main import app
from tests.test_pdf_parser import pdf
from tests.test_docx_api import word
from tests.test_file_comparison_api import xlsx


def test_parse_pdf() -> None:
    with TestClient(app) as client:
        response = client.post('/api/v1/documents/parse', files={'file': ('quote.PDF', pdf())})
    assert response.status_code == 200
    assert response.json()['vendor_name'] == 'Supplier B'
    assert response.json()['items'][0]['sku'] == 'P-001'


@pytest.mark.parametrize('formats', [('pdf', 'pdf'), ('xlsx', 'pdf'), ('docx', 'pdf'), ('xlsx', 'docx', 'pdf')])
def test_cross_format(formats: tuple[str, ...]) -> None:
    contents = {'pdf': pdf(), 'xlsx': xlsx('Supplier A'), 'docx': word()}
    with TestClient(app) as client:
        response = client.post('/api/v1/comparisons/files', files=[('files', (f'quote.{fmt}', contents[fmt])) for fmt in formats])
    assert response.status_code == 200
    body = response.json()
    assert len(body['documents']) == len(formats)
    assert len({d['id'] for d in body['documents']}) == len(formats)
    groups = {g['offers'][0]['sku']: g for g in body['matched_items']}
    assert len(groups) == 2
    if formats == ('xlsx', 'pdf'):
        assert groups['P-001']['cheapest_vendor_name'] == 'Supplier B'
        assert groups['T-125']['cheapest_vendor_name'] == 'Supplier A'
        assert groups['P-001']['percentage_price_difference'] == '5.04'
        assert body['unmatched_items'][0]['sku'] == 'ONLY-A'
        assert 'document_item_sets_differ' in body['warnings']


@pytest.mark.parametrize('blank', [False, True])
@pytest.mark.parametrize('multi', [False, True])
def test_pdf_errors(blank: bool, multi: bool) -> None:
    content = pdf(blank=True) if blank else b'bad'
    endpoint = '/api/v1/comparisons/files' if multi else '/api/v1/documents/parse'
    files = [('files', ('good.pdf', pdf())), ('files', ('bad.pdf', content))] if multi else [('file', ('bad.pdf', content))]
    with TestClient(app) as client:
        response = client.post(endpoint, files=files)
    assert response.status_code == 422
    assert ('OCR' in response.json()['detail']) == blank
    assert '/home/' not in response.text and 'Traceback' not in response.text
