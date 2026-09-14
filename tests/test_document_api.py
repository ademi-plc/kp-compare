from collections.abc import Iterator
from datetime import date
from io import BytesIO
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook

from app.main import app


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


def workbook_bytes(rows: list[list[object]]) -> bytes:
    workbook = Workbook()
    try:
        for row in rows:
            workbook.active.append(row)
        with BytesIO() as stream:
            workbook.save(stream)
            return stream.getvalue()
    finally:
        workbook.close()


@pytest.mark.parametrize("filename", ["supplier.xlsx", "Предложение.XLSX", "../../supplier.xlsx"])
def test_parse_quote(client: TestClient, filename: str) -> None:
    content = workbook_bytes([
        ["Поставщик:", "ООО Пример"],
        ["Дата:", date(2026, 9, 13)],
        ["Валюта: RUB"],
        ["Артикул", "Наименование", "Количество", "Цена без НДС", "Сумма"],
        ["A1", "Труба 50 × 20", 2, "12 500,00", 25000],
        ["Итого с НДС", 30000],
    ])
    response = client.post("/api/v1/documents/parse", files={"file": (filename, content)})
    assert response.status_code == 200
    body = response.json()
    assert body["source_file"] == filename
    assert body["vendor_name"] == "ООО Пример"
    assert body["currency"] == "RUB"
    assert body["quote_date"] == "2026-09-13"
    assert body["total_gross"] == "30000"
    assert body["total_net"] is None
    assert body["id"]
    item, = body["items"]
    assert item["sku"] == "A1"
    assert item["normalized_name"] == "труба 50x20"
    assert item["quantity"] == "2"
    assert item["unit_price_net"] == "12500.00"
    assert item["total_net"] == "25000"
    assert item["vat_rate"] is None


def test_no_table(client: TestClient) -> None:
    response = client.post("/api/v1/documents/parse", files={"file": ("empty.xlsx", workbook_bytes([["Привет"]]))})
    assert response.status_code == 200
    assert response.json()["items"] == []


@pytest.mark.parametrize("filename", ["file.doc", "file.txt", "file", "file.xlsm"])
def test_unsupported_extension(client: TestClient, filename: str) -> None:
    response = client.post("/api/v1/documents/parse", files={"file": (filename, b"data")})
    assert response.status_code == 415
    assert response.json() == {"detail": "Поддерживаются только файлы .xlsx, .docx и .pdf"}


@pytest.mark.parametrize("content", [b"not xlsx", b"", b"PK\x03\x04broken"])
def test_corrupt_xlsx(client: TestClient, content: bytes) -> None:
    response = client.post("/api/v1/documents/parse", files={"file": ("bad.xlsx", content)})
    assert response.status_code == 422
    assert response.json() == {"detail": "Не удалось прочитать файл: содержимое повреждено или не является XLSX"}


def test_invalid_xml(client: TestClient) -> None:
    with BytesIO() as stream:
        with ZipFile(stream, "w") as archive:
            archive.writestr("[Content_Types].xml", "<invalid>")
        content = stream.getvalue()
    response = client.post("/api/v1/documents/parse", files={"file": ("bad.xlsx", content)})
    assert response.status_code == 422
    assert "/home/" not in response.text and "Traceback" not in response.text


@pytest.mark.parametrize("filename", ["", "   ", None])
def test_empty_filename(client: TestClient, filename: str | None) -> None:
    # Explicit multipart preserves filename="", which HTTP clients may omit.
    disposition = 'form-data; name="file"'
    if filename is not None:
        disposition += f'; filename="{filename}"'
    content = f"--boundary\r\nContent-Disposition: {disposition}\r\nContent-Type: application/octet-stream\r\n\r\ndata\r\n--boundary--\r\n"
    response = client.post("/api/v1/documents/parse", content=content, headers={"Content-Type": "multipart/form-data; boundary=boundary"})
    assert response.status_code == 400
    assert response.json() == {"detail": "Не указано имя файла"}


def test_missing_file(client: TestClient) -> None:
    response = client.post("/api/v1/documents/parse")
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "file"]


def test_swagger_upload_schema_and_health(client: TestClient) -> None:
    assert client.get("/docs").status_code == 200
    schema = client.get("/openapi.json").json()
    operation = schema["paths"]["/api/v1/documents/parse"]["post"]
    body = operation["requestBody"]
    assert body["required"] is True
    reference = body["content"]["multipart/form-data"]["schema"]["$ref"]
    upload = schema["components"]["schemas"][reference.rsplit("/", 1)[-1]]
    assert upload["required"] == ["file"]
    assert upload["properties"]["file"]["format"] == "binary"
    response_ref = operation["responses"]["200"]["content"]["application/json"]["schema"]["$ref"]
    response_schema = schema["components"]["schemas"][response_ref.rsplit("/", 1)[-1]]
    assert response_schema["title"] == "QuoteDocument"
    assert {"id", "source_file"} <= set(response_schema["required"])
    assert "items" in response_schema["properties"]
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_manual_quote_regressions(client: TestClient) -> None:
    content = workbook_bytes([
        ["КП №", "KP-2026-0913"],
        ["Условия поставки:", "Доставка до склада покупателя"],
        ["Наименование", "Количество"],
        ["Труба ПВХ 50х20", 1],
    ])
    response = client.post("/api/v1/documents/parse", files={"file": ("quote.xlsx", content)})
    assert response.status_code == 200
    body = response.json()
    assert body["quote_number"] == "KP-2026-0913"
    assert body["delivery_terms"] == "Доставка до склада покупателя"
    item, = body["items"]
    assert item["raw_name"] == "Труба ПВХ 50х20"
    assert item["normalized_name"] == "труба пвх 50x20"
