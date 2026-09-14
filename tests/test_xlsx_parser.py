from datetime import date
from decimal import Decimal
from pathlib import Path
from uuid import UUID

import pytest
from openpyxl import Workbook

from app.parsers.xlsx import XlsxParseError, XlsxParser
from app.services.document_service import DocumentService


def save(tmp_path: Path, rows: list, name: str = "quote.xlsx") -> Path:
    workbook = Workbook()
    for row in rows:
        workbook.active.append(row)
    path = tmp_path / name
    workbook.save(path)
    workbook.close()
    return path


def parse(tmp_path: Path, rows: list):
    return XlsxParser().parse(save(tmp_path, rows))


def test_russian_quote(tmp_path):
    doc = parse(tmp_path, [
        ["Поставщик:", 'ООО "Ромашка"'],
        ["КП № 123-А от 13.09.2026"],
        ["Валюта: RUB"],
        ["Артикул", "Наименование", "Количество", "Ед. изм.", "Цена без НДС", "Сумма", "НДС"],
        ["A-1", "  ТРУБА 50 × 20  ", 2, "шт", "12 500,00", 25000, "20%"],
        ["Итого без НДС", 25000], ["НДС", 5000],
        ["Итого с НДС", 30000], ["Стоимость доставки", 500],
        ["Срок поставки: 5 дней"], ["Оплата:", "100% аванс"],
    ])
    assert doc.vendor_name == 'ООО "Ромашка"'
    assert doc.quote_number == "123-А"
    assert doc.quote_date == date(2026, 9, 13)
    assert doc.currency == "RUB"
    assert doc.total_net == Decimal(25000)
    assert doc.vat_amount == Decimal(5000)
    assert doc.total_gross == Decimal(30000)
    assert doc.delivery_cost == Decimal(500)
    assert doc.delivery_terms == "5 дней"
    assert doc.lead_time_days == 5
    assert doc.payment_terms == "100% аванс"
    item, = doc.items
    assert item.model_dump() == dict(sku="A-1", raw_name="  ТРУБА 50 × 20  ", normalized_name="труба 50x20", unit="шт", quantity=Decimal(2), unit_price_net=Decimal(12500), unit_price=None, price_basis="net", total_net=Decimal(25000), vat_rate=Decimal(20))
    assert "Ромашка" in doc.raw_text and "12 500,00" in doc.raw_text
    assert doc.source_file == "quote.xlsx"
    assert UUID(doc.id)


@pytest.mark.parametrize("headers", [
    ["арт.", "Наименование", "кол-во", "цена за ед.", "стоимость"],
    ["SKU", "Description", "Qty", "Unit Price", "Total"],
    ["product code", " PRODUCT  ", "quantity", "price", "amount"],
])
def test_headers(tmp_path, headers):
    doc = parse(tmp_path, [headers, ["A", "Pump", 2.5, 100, 250]])
    item, = doc.items
    assert item.quantity == Decimal("2.5")
    assert item.unit_price == 100 and item.unit_price_net is None and item.price_basis == "unknown"
    assert item.total_net == 250


@pytest.mark.parametrize("label", ["Итого", "Всего", "Итого с НДС", "Total"])
def test_summary_stops_table(tmp_path, label):
    doc = parse(tmp_path, [["Наименование", "Количество"], ["Товар", 1], [label, 100], ["Подпись", 2]])
    assert [i.raw_name for i in doc.items] == ["Товар"]


def test_visible_sheets_merged_headers_and_percent_format(tmp_path):
    wb = Workbook()
    ws = wb.active
    ws.title = "Первый"
    ws.append(["Компания:", "Acme"])
    ws.merge_cells("B1:D1")
    ws.append(["Description", "Qty", "VAT"])
    ws.append(["One", 1, 0.2])
    ws["C3"].number_format = "0%"
    ws.append(["Description", "Qty", "VAT"])
    ws.append(["Two", 2, "7,5%"])
    second = wb.create_sheet("Второй")
    second.append(["Наименование", "Артикул"])
    second.append(["Three", "A3"])
    hidden = wb.create_sheet("Скрытый")
    hidden.sheet_state = "hidden"
    hidden.append(["Наименование", "Количество"])
    hidden.append(["Secret", 5])
    path = tmp_path / "multi.xlsx"
    wb.save(path)
    wb.close()
    doc = XlsxParser().parse(path)
    assert len(doc.items) == 3
    assert doc.items[0].vat_rate == 20
    assert doc.items[1].vat_rate == Decimal("7.5")
    assert "Первый" in doc.raw_text and "Второй" in doc.raw_text
    assert "Secret" not in doc.raw_text
    assert doc.vendor_name == "Acme"


def test_short_gaps_and_bounded_search(tmp_path):
    doc = parse(tmp_path, [["Наименование", "Количество"], ["A", 1], [], ["B", 2], [], [], [], ["Not a product", 3]])
    assert [i.raw_name for i in doc.items] == ["A", "B"]


def test_no_table(tmp_path):
    doc = parse(tmp_path, [["Привет"], [], ["Просто описание"], ["Дата:", date(2026, 9, 13)]])
    assert doc.items == [] and doc.quote_date == date(2026, 9, 13)


def test_unknowns_and_no_calculations(tmp_path):
    doc = parse(tmp_path, [["Наименование", "Количество", "Цена", "Сумма", "НДС"], ["X", 2, 10, None, "неизвестно"]])
    item, = doc.items
    assert item.total_net is None and item.vat_rate is None and item.sku is None
    for field in ("vendor_name", "quote_number", "quote_date", "currency", "total_net", "vat_amount", "total_gross", "delivery_cost", "delivery_terms", "payment_terms", "lead_time_days", "warranty"):
        assert getattr(doc, field) is None


def test_ambiguous_columns(tmp_path):
    doc = parse(tmp_path, [["Наименование", "Количество", "Цена", "Цена"], ["A", 1, 10, 20]])
    assert doc.items[0].unit_price_net is None
    assert doc.items[0].quantity == 1
    doc = parse(tmp_path, [["Наименование", "Описание", "Количество"], ["A", "B", 1]])
    assert doc.items == []


@pytest.mark.parametrize("currency,expected", [("руб.", "RUB"), ("RUR", "RUB"), ("₽", "RUB"), ("$", "USD"), ("USD", "USD"), ("€", "EUR"), ("EUR", "EUR")])
def test_currency(tmp_path, currency, expected):
    assert parse(tmp_path, [[f"Валюта: {currency}"]]).currency == expected


def test_conflicting_metadata_and_ambiguous_amounts(tmp_path):
    doc = parse(tmp_path, [["Компания: A"], ["Компания: B"], ["RUB USD"], ["НДС", "20%"], ["Доставка", "5 дней"], ["Итого без НДС", 10, 20], ["Срок поставки: 5-10 дней"]])
    assert doc.vendor_name is None and doc.currency is None
    assert doc.vat_amount is None and doc.delivery_cost is None and doc.total_net is None
    assert doc.lead_time_days is None


def test_formula_errors_and_boolean_are_unknown(tmp_path):
    doc = parse(tmp_path, [["Наименование", "Артикул", "Количество", "Цена", "Сумма"], ["A", "sku", True, "#DIV/0!", "=1+2"]])
    item, = doc.items
    assert item.quantity is None and item.unit_price_net is None and item.total_net is None


@pytest.mark.parametrize("content", [b"not a workbook", b"", b"PK\x03\x04broken"])
def test_invalid_xlsx(tmp_path, content):
    path = tmp_path / "bad.xlsx"
    path.write_bytes(content)
    with pytest.raises(XlsxParseError, match="Не удалось прочитать XLSX") as error:
        XlsxParser().parse(path)
    assert error.value.__cause__ is not None


def test_service_preserves_legacy_and_selects_parser(tmp_path):
    path = save(tmp_path, [["Наименование", "Количество"], ["A", 1]], "quote.XLSX")
    service = DocumentService()
    assert len(service.parse_document(path).items) == 1
    assert len(service.parse_document(source_file=path).items) == 1
    assert len(service.parse_document(XlsxParser(), path).items) == 1
    with pytest.raises(ValueError, match="Неподдерживаемое расширение"):
        service.parse_document(tmp_path / "test.txt")


def test_native_total_precision_and_formatted_vat_rate(tmp_path):
    wb = Workbook()
    wb.active.append(["Итого без НДС", 12.345])
    wb.active.append(["НДС", 0.2])
    wb.active["B2"].number_format = "0%"
    path = tmp_path / "precision.xlsx"
    wb.save(path)
    wb.close()
    doc = XlsxParser().parse(path)
    assert doc.total_net == Decimal("12.345")
    assert doc.vat_amount is None


def test_ambiguous_repeated_header_disables_previous_mapping(tmp_path):
    doc = parse(tmp_path, [["Наименование", "Артикул"], ["A", "sku"], ["Описание", "Наименование", "Количество"], ["B", "C", 1]])
    assert [item.raw_name for item in doc.items] == ["A"]


def test_workbook_closed_even_on_extraction_error(tmp_path, monkeypatch):
    from app.parsers import xlsx

    path = save(tmp_path, [["A"]])
    wb = xlsx.load_workbook(path)
    closed = []
    monkeypatch.setattr(wb, "close", lambda: closed.append(True))
    monkeypatch.setattr(xlsx, "load_workbook", lambda *args, **kwargs: wb)
    def fail(*args):
        raise RuntimeError("extraction failed")
    monkeypatch.setattr(xlsx, "_sheet", fail)
    with pytest.raises(RuntimeError, match="extraction failed"):
        XlsxParser().parse(path)
    assert closed == [True]


@pytest.mark.parametrize("label", [
    "КП №", "КП №:", "КП N", "Коммерческое предложение №",
    "Коммерческое предложение №:",
])
def test_quote_number_in_neighboring_cell(tmp_path: Path, label: str) -> None:
    doc = parse(tmp_path, [[label, "KP-2026-0913"]])
    assert doc.quote_number == "KP-2026-0913"


@pytest.mark.parametrize("label", [
    "Условия поставки:", "Условия поставки", "Условия доставки",
    "Поставка", "Delivery terms",
])
def test_delivery_terms_in_neighboring_cell(tmp_path: Path, label: str) -> None:
    doc = parse(tmp_path, [
        ["Наименование", "Артикул"], ["Товар", "A1"],
        [label, "Доставка до склада покупателя"],
    ])
    assert doc.delivery_terms == "Доставка до склада покупателя"
    assert len(doc.items) == 1


@pytest.mark.parametrize("rows", [
    [["Номер", "KP-2026-0913"], ["Доставка до склада покупателя"]],
    [["КП №:", "A", "B"], ["Условия поставки:", "A", "B"]],
    [["КП №:"], ["Условия поставки:"]],
])
def test_metadata_requires_explicit_unambiguous_value(tmp_path: Path, rows: list) -> None:
    doc = parse(tmp_path, rows)
    assert doc.quote_number is None
    assert doc.delivery_terms is None


def test_delivery_terms_are_separate_from_lead_time(tmp_path: Path) -> None:
    doc = parse(tmp_path, [
        ["Условия поставки:", "Доставка до склада покупателя"],
        ["Срок поставки:", "5 дней"],
    ])
    assert doc.delivery_terms == "Доставка до склада покупателя"
    assert doc.lead_time_days == 5
