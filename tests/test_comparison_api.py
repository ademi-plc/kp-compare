from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


def quote(identifier: str, price: str = "100") -> dict[str, Any]:
    return {
        "id": identifier, "source_file": f"{identifier}.xlsx",
        "vendor_name": f"Supplier {identifier}", "currency": "RUB",
        "total_gross": price,
        "items": [{"sku": "A-1", "raw_name": "Труба ПВХ 50х20", "unit": "шт",
                   "quantity": "1", "unit_price_net": price}],
    }


def test_comparison_response(client: TestClient) -> None:
    response = client.post("/api/v1/comparisons", json={"documents": [quote("a"), quote("b", "125")]})
    assert response.status_code == 200
    body = response.json()
    group, = body["matched_items"]
    assert group["match_type"] == "exact_sku"
    assert isinstance(group["confidence"], float) and group["confidence"] == 1.0
    assert group["cheapest_vendor_name"] == "Supplier a"
    assert group["lowest_unit_price"] == "100"
    assert group["highest_unit_price"] == "125"
    assert group["absolute_price_difference"] == "25"
    assert group["percentage_price_difference"] == "25.00"
    assert group["offers"][0]["total_net"] is None
    assert body["unmatched_items"] == []
    assert body["warnings"] == []
    assert body["documents"][0]["source_file"] == "a.xlsx"
    assert body["documents"][0]["total_gross"] == "100"
    assert body["documents"][0]["delivery_terms"] is None
    assert body["cheapest_total_document_id"] == "a"


def test_unmatched_and_warnings(client: TestClient) -> None:
    a = quote("a")
    a["items"].append({"raw_name": "Холодильник"})
    response = client.post("/api/v1/comparisons", json={"documents": [a, quote("b")]})
    assert response.status_code == 200
    body = response.json()
    unmatched, = body["unmatched_items"]
    assert unmatched["document_id"] == "a"
    assert unmatched["raw_name"] == "Холодильник"
    assert "document_item_sets_differ" in body["warnings"]
    assert body["cheapest_total_document_id"] is None


@pytest.mark.parametrize("payload", [
    {}, {"documents": []}, {"documents": [quote("a")]},
    {"documents": [quote("a"), {}]},
    {"documents": [quote("a"), {"id": "b", "source_file": "b.xlsx", "items": [{"quantity": "invalid"}]}]},
    {"documents": [quote("a"), quote("a")]},
    {"documents": None},
])
def test_validation_errors(client: TestClient, payload: dict[str, Any]) -> None:
    response = client.post("/api/v1/comparisons", json=payload)
    assert response.status_code == 422
    errors = response.json()["detail"]
    assert isinstance(errors, list)
    assert errors[0]["loc"][:2] == ["body", "documents"]


def test_three_documents(client: TestClient) -> None:
    response = client.post("/api/v1/comparisons", json={"documents": [quote("a"), quote("b", "125"), quote("c", "150")]})
    assert response.status_code == 200
    assert len(response.json()["documents"]) == 3
    group, = response.json()["matched_items"]
    assert len(group["offers"]) == 3


@pytest.mark.parametrize("currency", ["USD", None])
def test_incomparable_currencies(client: TestClient, currency: str | None) -> None:
    b = quote("b", "125")
    b["currency"] = currency
    response = client.post("/api/v1/comparisons", json={"documents": [quote("a"), b]})
    assert response.status_code == 200
    body = response.json()
    group, = body["matched_items"]
    assert group["cheapest_vendor_name"] is None
    assert group["lowest_unit_price"] is None
    assert ("currencies_differ" if currency else "currency_missing") in body["warnings"]


def test_rounded_percentage_serialization(client: TestClient) -> None:
    response = client.post("/api/v1/comparisons", json={"documents": [quote("a", "850"), quote("b", "920")]})
    assert response.status_code == 200
    assert response.json()["matched_items"][0]["percentage_price_difference"] == "8.24"


def test_swagger_schema_and_existing_routes(client: TestClient) -> None:
    assert client.get("/docs").status_code == 200
    schema = client.get("/openapi.json").json()
    operation = schema["paths"]["/api/v1/comparisons"]["post"]
    assert operation["requestBody"]["content"]["application/json"]["schema"]["$ref"].endswith("/ComparisonRequest")
    request = schema["components"]["schemas"]["ComparisonRequest"]
    assert request["required"] == ["documents"]
    assert request["properties"]["documents"]["minItems"] == 2
    assert operation["responses"]["200"]["content"]["application/json"]["schema"]["$ref"].endswith("/ComparisonResult")
    assert "post" in schema["paths"]["/api/v1/documents/parse"]
    response = client.get("/health")
    assert response.status_code == 200 and response.json() == {"status": "ok"}
