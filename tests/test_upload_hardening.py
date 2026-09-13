from collections.abc import Iterator

from fastapi.testclient import TestClient

from app.main import app


def oversized_body() -> Iterator[bytes]:
    yield b'--boundary\r\nContent-Disposition: form-data; name="file"; filename="large.xlsx"\r\n\r\n'
    for _ in range(26 * 1024):
        yield b'x' * 1024
    yield b'\r\n--boundary--\r\n'


def test_oversized_stream_is_413() -> None:
    with TestClient(app) as client:
        response = client.post('/api/v1/documents/parse', content=oversized_body(),
                               headers={'Content-Type': 'multipart/form-data; boundary=boundary'})
    assert response.status_code == 413
    assert 'traceback' not in response.text.lower()


def test_small_limit_boundary_and_multi_request(monkeypatch) -> None:
    from app.api import uploads
    from tests.test_document_api import workbook_bytes

    content = workbook_bytes([['Description', 'Qty'], ['Pump', 1]])
    monkeypatch.setattr(uploads, 'MAX_UPLOAD_BYTES', len(content))
    with TestClient(app) as client:
        assert client.post('/api/v1/documents/parse', files={'file': ('a.xlsx', content)}).status_code == 200
        response = client.post('/api/v1/comparisons/files', files=[
            ('files', ('a.xlsx', content)), ('files', ('b.xlsx', content + b'x'))])
        assert response.status_code == 413
        assert 'matched_items' not in response.json()


def test_stream_limit_closes_spools(monkeypatch) -> None:
    import asyncio
    from tempfile import SpooledTemporaryFile
    from starlette.datastructures import Headers
    from starlette import formparsers
    from app.api import uploads

    opened = []
    def temporary(*args, **kwargs):
        stream = SpooledTemporaryFile(*args, **kwargs)
        opened.append(stream)
        return stream
    monkeypatch.setattr(formparsers, 'SpooledTemporaryFile', temporary)
    monkeypatch.setattr(uploads, 'MAX_UPLOAD_BYTES', 10)
    async def body():
        yield b'--b\r\nContent-Disposition: form-data; name="file"; filename="a.xlsx"\r\n\r\n'
        yield b'123456'
        yield b'123456'
        raise AssertionError('Upload should have stopped before reading another chunk')
    async def run():
        parser = uploads._LimitedParser(Headers({'content-type': 'multipart/form-data; boundary=b'}), body())
        try:
            await parser.parse()
        except uploads.UploadTooLarge:
            return
        raise AssertionError('Expected upload limit')
    asyncio.run(run())
    assert opened and all(stream.closed for stream in opened)
