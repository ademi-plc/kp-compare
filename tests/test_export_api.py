from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app.main import app
from tests.test_file_comparison_api import xlsx
from tests.test_docx_api import word
from tests.test_pdf_parser import pdf

ENDPOINT = '/api/v1/comparisons/export.xlsx'


@pytest.mark.parametrize("mixed", [False, True])
def test_files_comparison_then_export(mixed):
    with TestClient(app) as client:
        comparison = client.post('/api/v1/comparisons/files', files=[
            ('files', ('a.xlsx', xlsx('Supplier A'))),
            ('files', ('b.docx', word()) if mixed else ('b.xlsx', xlsx('Supplier B'))),
        ] + ([('files', ('c.pdf', pdf()))] if mixed else []))
        assert comparison.status_code == 200
        response = client.post(ENDPOINT, json=comparison.json())
        assert response.status_code == 200
        assert response.headers['content-type'] == 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        assert response.headers['content-disposition'] == 'attachment; filename="kp-compare-result.xlsx"'
        book = load_workbook(BytesIO(response.content))
        assert book['Сравнение']['E7'].data_type == 'n'
        assert book['Несопоставленные']['C2'].value == 'ONLY-A'
        book.close()
        assert client.get('/').status_code == 200
        assert client.get('/health').status_code == 200


@pytest.mark.parametrize('payload', [{}, {'documents': None}, {'documents': [{}]},
    {'documents': [], 'raw_text': 'SECRET'},
    {'documents': [], 'matched_items': [{'match_type': 'invalid'}]},
    {'documents': [{'id': 'a', 'source_file': 'a', 'total_net': 'NaN'}]}])
def test_invalid_result(payload):
    with TestClient(app) as client:
        assert client.post(ENDPOINT, json=payload).status_code == 422


def test_raw_text_not_exported():
    with TestClient(app) as client:
        response = client.post('/api/v1/comparisons', json={'documents': [
            {'id': str(i), 'source_file': f'{i}.xlsx', 'raw_text': 'SECRET_RAW_TEXT'} for i in range(2)
        ]})
        assert response.status_code == 200
        exported = client.post(ENDPOINT, json=response.json())
        assert exported.status_code == 200
        book = load_workbook(BytesIO(exported.content))
        assert all('SECRET_RAW_TEXT' not in str(cell.value) for sheet in book for row in sheet for cell in row)
        book.close()


def test_unexpected_error_is_not_exposed(monkeypatch):
    def fail(result):
        raise RuntimeError('/private/path INTERNAL SECRET')
    monkeypatch.setattr('app.api.routes.comparisons.build_comparison_workbook', fail)
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.post(ENDPOINT, json={'documents': []})
        assert response.status_code == 500
        assert 'SECRET' not in response.text and '/private' not in response.text


def test_export_reuses_public_result_schema():
    with TestClient(app) as client:
        schema = client.get('/openapi.json').json()
    body = schema['paths'][ENDPOINT]['post']['requestBody']
    assert body['content']['application/json']['schema']['$ref'] == '#/components/schemas/ComparisonResult'
    assert 'ComparisonResult' in schema['components']['schemas']
    assert 'ComparisonResult-Output' not in schema['components']['schemas']
