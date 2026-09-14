"""Conservative XLSX extraction; no inferred totals or formula evaluation."""

import re
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from uuid import uuid4
from zipfile import BadZipFile
from typing import Any

from openpyxl import load_workbook
from openpyxl.cell.cell import Cell, MergedCell
from openpyxl.worksheet.worksheet import Worksheet
from openpyxl.utils.exceptions import InvalidFileException

from app.domain.models import QuoteDocument, QuoteItem, ExtractionDiagnostics
from app.normalization.numbers import parse_decimal, parse_percentage
from app.normalization.text import normalize_product_name, normalize_text
from app.parsers.base import BaseDocumentParser


# Tuples keep the vocabulary immutable. Matching is exact after normalization.
_HEADERS = (
    ("sku", ("артикул", "арт.", "арт", "код", "код товара", "sku", "product code")),
    ("raw_name", ("наименование", "товар", "позиция", "описание", "продукция", "nomenclature", "description", "product", "item")),
    ("quantity", ("количество", "кол-во", "кол.", "qty", "quantity")),
    ("unit", ("ед.", "ед. изм.", "единица", "единица измерения", "unit")),
    ("unit_price", ("цена", "цена за ед.", "цена за единицу", "стоимость за ед.", "unit price", "price")),
    ("unit_price_net", ("цена без ндс", "price excluding vat", "net price")),
    ("unit_price_gross", ("цена с ндс", "price including vat", "gross price")),
    ("total_net", ("сумма", "стоимость", "всего", "итого по позиции", "amount", "total", "сумма без ндс")),
    ("vat_rate", ("ндс", "ставка ндс", "vat", "vat rate")),
)
_LABELS = (
    ("total_net", ("итого без ндс", "сумма без ндс")),
    ("vat_amount", ("ндс", "сумма ндс")),
    ("total_gross", ("итого с ндс", "всего с ндс", "общая сумма")),
    ("delivery_cost", ("доставка", "стоимость доставки")),
    ("vendor_name", ("поставщик", "компания")),
    ("quote_number", ("коммерческое предложение №", "кп №", "кп n")),
    ("quote_date", ("дата", "дата кп")),
    ("delivery_terms", ("условия поставки", "условия доставки", "поставка", "delivery terms", "срок поставки")),
    ("payment_terms", ("условия оплаты", "оплата")),
)
_MONEY_FIELDS = frozenset(("total_net", "vat_amount", "total_gross", "delivery_cost"))
_STOP = re.compile(
    r"^(?:итого|всего|total|grand total|доставка|стоимость доставки|"
    r"сумма без ндс|общая сумма|ндс|сумма ндс|условия|срок поставки|"
    r"поставка|delivery terms|оплата|комментарий|примечание|подпись|банковские реквизиты|"
    r"реквизиты|инн|кпп|р/с|расчетный счет)(?:\b|:)", re.IGNORECASE
)


class XlsxParseError(ValueError):
    """The source cannot be read as an XLSX workbook."""


def _text(value: object) -> str | None:
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, (str, int, float, Decimal, bool)):
        result = str(value)
        return result if result.strip() else None
    return None


def _key(value: object) -> str:
    return (normalize_text(_text(value)) or "").rstrip(":").strip()


def _columns(row: tuple[Cell | MergedCell, ...]) -> dict[str, int]:
    result = {}
    for field, aliases in _HEADERS:
        matches = [i for i, cell in enumerate(row) if _key(cell.value) in aliases]
        if len(matches) == 1:
            result[field] = matches[0]
    if "raw_name" in result and any(
        field in result for field in ("sku", "quantity", "unit_price_net", "unit_price", "unit_price_gross", "total_net")
    ):
        return result
    return {}


def _number(cell: Cell | MergedCell, *, percentage: bool = False) -> Decimal | None:
    value = cell.value
    if cell.data_type == "e" or isinstance(value, bool):
        return None
    if not isinstance(value, (str, int, float, Decimal)):
        return None
    if percentage:
        result = parse_percentage(value)
        # Excel stores 20% as 0.2. Ignore quoted and escaped literal percent signs.
        fmt = re.sub(r'"[^"]*"|\\.', "", cell.number_format)
        if result is not None and not isinstance(value, str) and "%" in fmt:
            return result * 100
        return result
    return parse_decimal(value)


def _item(row: tuple[Cell | MergedCell, ...], columns: dict[str, int]) -> QuoteItem | None:
    name_cell = row[columns["raw_name"]]
    name = _text(name_cell.value)
    if not isinstance(name_cell.value, str) or not name or name_cell.data_type == "e":
        return None
    values: dict[str, Any] = {"raw_name": name, "normalized_name": normalize_product_name(name)}
    for field, index in columns.items():
        cell = row[index]
        if field in ("sku", "unit"):
            values[field] = _text(cell.value) if cell.data_type != "e" else None
        elif field != "raw_name":
            values[field] = _number(cell, percentage=field == "vat_rate")
    # A name alone could be a note or signature, so require supporting data.
    if not any(values.get(field) is not None for field in ("sku", "quantity", "unit_price_net", "unit_price", "unit_price_gross", "total_net")):
        return None
    if 'unit_price_gross' in columns:
        gross = values.pop('unit_price_gross', None)
        if 'unit_price' not in columns:
            values['unit_price'] = gross
            values['price_basis'] = 'gross'
    return QuoteItem(**values)


def _date(value: str) -> date | None:
    for pattern in ("%d.%m.%Y", "%Y-%m-%d", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(value.strip(), pattern).date()
        except ValueError:
            continue  # Explicitly try only these unambiguous date formats.
    return None


def _labeled_value(text: str, label: str, following: list[str]) -> str | None:
    # Normalize both sides: NFKC converts the numero sign to "No".
    # A standalone label must have exactly one unambiguous neighboring value.
    if _key(text) == _key(label):
        return following[0] if len(following) == 1 else None
    match = re.fullmatch(re.escape(label) + r"(?:\s*:\s*|\s+)(.+)", text, re.IGNORECASE)
    if match:
        return match.group(1).strip()
    # Number labels commonly have no space after №.
    if label.endswith("№"):
        match = re.fullmatch(re.escape(label) + r"\s*(\S.*)", text, re.IGNORECASE)
        if match:
            return match.group(1).strip()
    return None


def _metadata(row: tuple[Cell | MergedCell, ...], candidates: dict[str, set[Any]]) -> None:
    cells = [cell for cell in row if _text(cell.value) is not None and cell.data_type != "e"]
    texts = [_text(cell.value) for cell in cells]
    for index, text in enumerate(texts):
        # Preserve spelling while normalizing whitespace for label matching.
        clean = re.sub(r"\s+", " ", text).strip()
        for field, labels in _LABELS:
            for label in labels:
                value = _labeled_value(clean, label, texts[index + 1:])
                if value is None:
                    continue
                if field in _MONEY_FIELDS:
                    # Do not turn a VAT rate or delivery duration into money.
                    if not re.fullmatch(r"(?:(?:RUB|RUR|руб\.?|₽|USD|\$|EUR|€)\s*)?[\d\s.,'+\-]+(?:\s*(?:RUB|RUR|руб\.?|₽|USD|\$|EUR|€))?", value, re.IGNORECASE):
                        continue
                    if _key(clean) == label and len(cells[index + 1:]) == 1:
                        value_cell = cells[-1]
                        if "%" in value_cell.number_format:
                            continue
                        parsed = _number(value_cell)
                    else:
                        parsed = parse_decimal(value)
                elif field == "quote_date":
                    parsed = _date(value)
                elif field == "quote_number":
                    match = re.fullmatch(r"([^\s:]+)(?:\s+от\s+(\d{2}\.\d{2}\.\d{4}))?", value)
                    parsed = match.group(1) if match else None
                    if match and match.group(2) and (quote_date := _date(match.group(2))):
                        candidates.setdefault("quote_date", set()).add(quote_date)
                else:
                    parsed = value
                if parsed is not None:
                    # Keep duration text as a fallback, not a conflicting delivery condition.
                    target = "delivery_time_text" if field == "delivery_terms" and label == "срок поставки" else field
                    candidates.setdefault(target, set()).add(parsed)
                if field == "delivery_terms" and label == "срок поставки":
                    days = re.fullmatch(r"(\d+)\s*(?:дней|дня|день|дн\.?)", value, re.IGNORECASE)
                    candidates.setdefault("lead_time_days", set()).add(int(days.group(1)) if days else None)


def _currency(text: str) -> set[str]:
    result = set()
    for currency, pattern in (
        ("RUB", r"(?<!\w)(?:RUB|RUR|руб)(?!\w)|₽"),
        ("USD", r"(?<!\w)USD(?!\w)|\$"),
        ("EUR", r"(?<!\w)EUR(?!\w)|€"),
    ):
        if re.search(pattern, text, re.IGNORECASE):
            result.add(currency)
    return result


def _sheet(sheet: Worksheet, candidates: dict[str, set[Any]]) -> tuple[list[QuoteItem], list[str]]:
    items, lines = [], [f"[{sheet.title}]"]
    columns: dict[str, int] = {}
    gap = 0
    for row in sheet.iter_rows():
        texts = [_text(cell.value) for cell in row]
        nonempty = [text for text in texts if text is not None]
        if nonempty:
            lines.append(" | ".join(nonempty))
        else:
            gap += 1
            if gap > 2:
                columns = {}
            continue
        headers = _columns(row)
        if headers:
            columns, gap = headers, 0
            continue
        recognized = [field for field, aliases in _HEADERS
                      for text in nonempty if _key(text) in aliases]
        if "raw_name" in recognized and len(recognized) >= 2:
            columns = {}
            continue
        first = _key(nonempty[0])
        name = _key(row[columns["raw_name"]].value) if columns else ""
        metadata_row = any(
            _key(text) == _key(label) or _labeled_value(text, label, []) is not None
            for text in nonempty for _, labels in _LABELS for label in labels
        )
        if _STOP.match(first) or _STOP.match(name) or metadata_row:
            columns = {}
        if columns:
            item = _item(row, columns)
            if item is not None:
                items.append(item)
                gap = 0
                continue
            gap += 1
            if gap > 2:
                columns = {}
        _metadata(row, candidates)
    return items, lines


class XlsxParser(BaseDocumentParser):
    def parse(self, source_file: Path) -> QuoteDocument:
        source_file = Path(source_file)
        try:
            # Normal mode supports merged cells and closes the underlying archive
            # during loading; the workbook is also closed explicitly below.
            workbook = load_workbook(source_file, data_only=True, keep_links=False)
        except (BadZipFile, InvalidFileException, SyntaxError, OSError, ValueError, KeyError) as exc:
            raise XlsxParseError(f"Не удалось прочитать XLSX-файл {source_file.name}: {exc}") from exc
        try:
            candidates: dict[str, set[Any]] = {}
            items, lines = [], []
            sheets_scanned = 0
            for sheet in workbook.worksheets:
                if sheet.sheet_state == "visible":
                    sheets_scanned += 1
                    sheet_items, sheet_lines = _sheet(sheet, candidates)
                    items.extend(sheet_items)
                    lines.extend(sheet_lines)
            raw_text = "\n".join(lines)
            # Sheet titles are provenance, not evidence of document currency.
            candidates["currency"] = _currency("\n".join(line for line in lines if not line.startswith("[")))
            duration_text = candidates.pop("delivery_time_text", set())
            candidates.setdefault("delivery_terms", duration_text)
            metadata = {field: next(iter(values)) for field, values in candidates.items() if len(values) == 1}
            return QuoteDocument(id=str(uuid4()), source_file=source_file.name, items=items, raw_text=raw_text,
                                 diagnostics=ExtractionDiagnostics.from_items('xlsx', items, sheets_scanned=sheets_scanned), **metadata)
        finally:
            workbook.close()
