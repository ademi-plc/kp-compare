from collections.abc import Iterator
from html.parser import HTMLParser

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


class Controls(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.elements: dict[str, dict[str, str | None]] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        if attributes.get('id'):
            self.elements[attributes['id']] = attributes


def test_home_and_upload_controls(client: TestClient) -> None:
    response = client.get('/')
    assert response.status_code == 200
    assert response.headers['content-type'].startswith('text/html')
    assert 'KP Compare' in response.text
    assert 'Сравнить КП' in response.text
    parser = Controls()
    parser.feed(response.text)
    control = parser.elements['file-input']
    assert control['type'] == 'file' and 'multiple' in control
    assert control['accept'] == '.xlsx,.docx,.pdf'
    assert 'disabled' in parser.elements['compare-button']
    assert parser.elements['upload-error']['role'] == 'alert'
    assert parser.elements['status']['aria-live'] == 'polite'


@pytest.mark.parametrize(('path', 'content_type', 'marker'), [
    ('/static/styles.css', 'text/css', '--primary'),
    ('/static/app.js', 'javascript', '/api/v1/comparisons/files'),
])
def test_static_assets(client: TestClient, path: str, content_type: str, marker: str) -> None:
    response = client.get(path)
    assert response.status_code == 200
    assert content_type in response.headers['content-type']
    assert marker in response.text


def test_existing_routes_and_swagger(client: TestClient) -> None:
    assert client.get('/health').json() == {'status': 'ok'}
    assert client.get('/docs').status_code == 200
    paths = client.get('/openapi.json').json()['paths']
    for path in ('/api/v1/documents/parse', '/api/v1/comparisons', '/api/v1/comparisons/files'):
        assert 'post' in paths[path]
    assert '/' not in paths


def test_static_does_not_serve_python(client: TestClient) -> None:
    assert client.get('/static/routes.py').status_code == 404
    assert client.get('/static/%2e%2e/routes.py').status_code == 404


def test_excel_download_controls(client: TestClient) -> None:
    page = client.get('/')
    parser = Controls()
    parser.feed(page.text)
    assert parser.elements['export-button']['type'] == 'button'
    assert 'hidden' in parser.elements['results']
    assert parser.elements['export-error']['role'] == 'alert'
    script = client.get('/static/app.js').text
    for marker in ['/api/v1/comparisons/export.xlsx', 'JSON.stringify(state.comparisonResult)',
                   'URL.createObjectURL', 'URL.revokeObjectURL', 'state.exporting']:
        assert marker in script
    assert 'innerHTML' not in script


def test_home_references_current_assets(client):
    import re
    from hashlib import sha256
    from app.web.routes import WEB_DIRECTORY
    response=client.get('/')
    assert response.headers['cache-control']=='no-cache'
    for asset in ('app.js','styles.css'):
        version=sha256((WEB_DIRECTORY/'static'/asset).read_bytes()).hexdigest()[:16]
        url=f'/static/{asset}?v={version}'
        assert url in response.text
        assert client.get(url).content==(WEB_DIRECTORY/'static'/asset).read_bytes()
