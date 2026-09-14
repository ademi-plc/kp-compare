from collections.abc import Iterator
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook

from app.main import app


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


def xlsx(vendor: str, currency: str = "RUB", *, empty: bool = False) -> bytes:
    workbook = Workbook()
    try:
        sheet = workbook.active
        sheet.append(["Поставщик:", vendor])
        sheet.append(["Валюта:", currency])
        if not empty:
            sheet.append(["Артикул", "Наименование", "Количество", "Ед. изм.", "Цена без НДС"])
            if vendor == "Supplier A":
                sheet.append(["P-001", "Насос Grundfos 50 × 20", 1, "шт", 12500])
                sheet.append(["T-125", "Труба ПВХ 50х20", 1, "шт", 850])
                sheet.append(["ONLY-A", "Фильтр сетчатый", 1, "шт", 1900])
            else:
                sheet.append(["P-001", "Насос Grundfos 50x20", 1, "шт", 11900])
                sheet.append(["T-125", "Труба ПВХ 50 × 20", 1, "шт", 920])
        with BytesIO() as stream:
            workbook.save(stream)
            return stream.getvalue()
    finally:
        workbook.close()


def test_realistic_comparison(client: TestClient) -> None:
    response = client.post("/api/v1/comparisons/files", files=[
        ("files", ("a.xlsx", xlsx("Supplier A"))),
        ("files", ("b.XLSX", xlsx("Supplier B"))),
    ])
    assert response.status_code == 200
    body = response.json()
    assert [d["vendor_name"] for d in body["documents"]] == ["Supplier A", "Supplier B"]
    assert [d["source_file"] for d in body["documents"]] == ["a.xlsx", "b.XLSX"]
    assert all(d["currency"] == "RUB" for d in body["documents"])
    groups = {g["offers"][0]["sku"]: g for g in body["matched_items"]}
    for sku, vendor, difference, percentage in [
        ("P-001", "Supplier B", "600", "5.04"),
        ("T-125", "Supplier A", "70", "8.24"),
    ]:
        group = groups[sku]
        assert group["match_type"] == "exact_sku"
        assert group["cheapest_vendor_name"] == vendor
        assert group["absolute_price_difference"] == difference
        assert group["percentage_price_difference"] == percentage
        assert [o["vendor_name"] for o in group["offers"]] == ["Supplier A", "Supplier B"]
    unmatched, = body["unmatched_items"]
    assert unmatched["sku"] == "ONLY-A" and unmatched["vendor_name"] == "Supplier A"
    assert "document_item_sets_differ" in body["warnings"]


@pytest.mark.parametrize(("count", "status"), [(0, 422), (1, 422), (3, 200), (5, 200), (6, 422)])
def test_file_count(client: TestClient, count: int, status: int) -> None:
    response = client.post("/api/v1/comparisons/files", files=[
        ("files", (f"{i}.xlsx", xlsx(f"Supplier {i}"))) for i in range(count)
    ])
    assert response.status_code == status
    if status == 200:
        assert len(response.json()["documents"]) == count


@pytest.mark.parametrize("extension", ["doc", "txt"])
def test_unsupported_file(client: TestClient, extension: str) -> None:
    response = client.post("/api/v1/comparisons/files", files=[
        ("files", ("good.xlsx", xlsx("Supplier A"))),
        ("files", (f"bad.{extension}", b"bad")),
    ])
    assert response.status_code == 415
    assert "matched_items" not in response.json()


def test_extensions_checked_before_parsing(client: TestClient) -> None:
    response = client.post("/api/v1/comparisons/files", files=[
        ("files", ("corrupt.xlsx", b"bad")), ("files", ("unsupported.doc", b"bad")),
    ])
    assert response.status_code == 415


def test_corrupt_file_error_is_atomic_and_safe(client: TestClient) -> None:
    response = client.post("/api/v1/comparisons/files", files=[
        ("files", ("good.xlsx", xlsx("Supplier A"))),
        ("files", ("/client/private/bad.xlsx", b"not xlsx")),
    ])
    assert response.status_code == 422
    assert response.json() == {"detail": "Не удалось прочитать XLSX-файл: bad.xlsx"}


@pytest.mark.parametrize("filename", ["", "   ", None])
def test_missing_filename(client: TestClient, filename: str | None) -> None:
    disposition = 'form-data; name="files"'
    if filename is not None:
        disposition += f'; filename="{filename}"'
    content = (f'--boundary\r\nContent-Disposition: form-data; name="files"; filename="a.xlsx"\r\n\r\nx\r\n'
               f'--boundary\r\nContent-Disposition: {disposition}\r\n\r\nx\r\n--boundary--\r\n')
    response = client.post("/api/v1/comparisons/files", content=content,
                           headers={"Content-Type": "multipart/form-data; boundary=boundary"})
    assert response.status_code == 400


def test_duplicate_filenames_and_input_order(client: TestClient) -> None:
    response = client.post("/api/v1/comparisons/files", files=[
        ("files", ("quote.xlsx", xlsx("Supplier Z"))),
        ("files", ("quote.xlsx", xlsx("Supplier B"))),
    ])
    assert response.status_code == 200
    docs = response.json()["documents"]
    assert [d["source_file"] for d in docs] == ["quote.xlsx", "quote.xlsx"]
    assert [d["vendor_name"] for d in docs] == ["Supplier Z", "Supplier B"]
    assert len({d["id"] for d in docs}) == 2


def test_no_table(client: TestClient) -> None:
    response = client.post("/api/v1/comparisons/files", files=[
        ("files", ("a.xlsx", xlsx("Supplier A"))),
        ("files", ("b.xlsx", xlsx("Supplier B", empty=True))),
    ])
    assert response.status_code == 200
    assert response.json()["matched_items"] == []
    assert len(response.json()["unmatched_items"]) == 3


def test_different_currencies(client: TestClient) -> None:
    response = client.post("/api/v1/comparisons/files", files=[
        ("files", ("a.xlsx", xlsx("Supplier A"))),
        ("files", ("b.xlsx", xlsx("Supplier B", "USD"))),
    ])
    assert response.status_code == 200
    body = response.json()
    assert "currencies_differ" in body["warnings"]
    assert all(g["cheapest_vendor_name"] is None for g in body["matched_items"])


def test_swagger_and_old_workflow(client: TestClient) -> None:
    assert client.get("/docs").status_code == 200
    schema = client.get("/openapi.json").json()
    operation = schema["paths"]["/api/v1/comparisons/files"]["post"]
    ref = operation["requestBody"]["content"]["multipart/form-data"]["schema"]["$ref"]
    body = schema["components"]["schemas"][ref.rsplit("/", 1)[-1]]
    assert body["required"] == ["files"]
    files = body["properties"]["files"]
    assert files["type"] == "array" and files["items"]["format"] == "binary"
    assert files["minItems"] == 2 and files["maxItems"] == 5
    assert client.get("/health").json() == {"status": "ok"}
    docs = []
    for name in ("Supplier A", "Supplier B"):
        response = client.post("/api/v1/documents/parse", files={"file": ("quote.xlsx", xlsx(name))})
        assert response.status_code == 200
        docs.append(response.json())
    assert client.post("/api/v1/comparisons", json={"documents": docs}).status_code == 200
