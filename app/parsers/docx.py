"""Conservative extraction from body paragraphs and ordinary Word tables."""
import re
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import uuid4
from zipfile import BadZipFile

from docx import Document
from docx.opc.exceptions import PackageNotFoundError
from docx.table import Table
from docx.text.paragraph import Paragraph

from app.domain.models import QuoteDocument, QuoteItem, ExtractionDiagnostics
from app.normalization.numbers import parse_decimal, parse_percentage
from app.normalization.text import normalize_product_name
from app.parsers.base import BaseDocumentParser
from app.parsers.xlsx import _HEADERS, _LABELS, _MONEY_FIELDS, _STOP, _currency, _key, _labeled_value

_LABELS_DOCX = _LABELS + (
    ("vendor_name", ("организация",)),
    ("delivery_terms", ("срок доставки",)),
    ("warranty", ("гарантия", "гарантийный срок")),
    ("currency", ("валюта",)),
)


class DocxParseError(ValueError):
    """The file is not a readable Word document."""


def _is_label(text: str) -> bool:
    return any(_key(text) == _key(label) or
               ((":" in text or "№" in text) and
                _labeled_value(text, label, []) is not None)
               for _, labels in _LABELS_DOCX for label in labels)


def _metadata(texts: list[str], candidates: dict[str, set[Any]]) -> None:
    texts = [re.sub(r"\s+", " ", text).strip() for text in texts if text.strip()]
    for index, text in enumerate(texts):
        for field, labels in _LABELS_DOCX:
            for label in labels:
                following = texts[index + 1:]
                if any(_is_label(value) for value in following):
                    following = []
                value = _labeled_value(text, label, following)
                if not value or _is_label(value):
                    continue
                parsed: Any = value
                target = field
                if field in _MONEY_FIELDS:
                    if not re.fullmatch(r"(?:(?:RUB|RUR|руб\.?|₽|USD|\$|EUR|€)\s*)?[\d\s.,'+\-]+(?:\s*(?:RUB|RUR|руб\.?|₽|USD|\$|EUR|€))?", value, re.I):
                        continue
                    parsed = parse_decimal(value)
                elif field == "quote_date":
                    parsed = None
                    for fmt in ("%d.%m.%Y", "%d/%m/%Y", "%Y-%m-%d"):
                        try:
                            parsed = datetime.strptime(value, fmt).date()
                            break
                        except ValueError:
                            continue  # Try the next explicitly supported date format.
                elif field == "quote_number":
                    parsed = value if re.fullmatch(r"[^\s:]+", value) else None
                elif field == "currency":
                    continue  # Collected from explicit currency tokens in raw text.
                elif label in ("срок поставки", "срок доставки"):
                    target = "delivery_time_text"
                    days = re.fullmatch(r"(\d+)\s+(?:календарных\s+)?(?:дней|дня|день|дн\.?)", value, re.I)
                    candidates.setdefault("lead_time_days", set()).add(int(days.group(1)) if days else None)
                if parsed is not None:
                    candidates.setdefault(target, set()).add(parsed)


def _columns(row: list[str]) -> dict[str, int]:
    columns = {}
    for field, aliases in _HEADERS:
        matches = [i for i, text in enumerate(row) if _key(text) in aliases]
        if len(matches) == 1:
            columns[field] = matches[0]
    if "raw_name" in columns and any(k in columns for k in ("sku", "quantity", "unit_price_net", "unit_price", "unit_price_gross", "total_net")):
        return columns
    return {}


def _item(row: list[str], columns: dict[str, int]) -> QuoteItem | None:
    values: dict[str, Any] = {}
    for field, index in columns.items():
        text = row[index] if index < len(row) else ""
        if field in ("raw_name", "sku", "unit"):
            values[field] = text if text.strip() else None
        else:
            values[field] = parse_percentage(text) if field == "vat_rate" else parse_decimal(text)
    if not values.get("raw_name") or not any(values.get(k) is not None for k in ("sku", "quantity", "unit_price_net", "unit_price", "unit_price_gross", "total_net")):
        return None
    values["normalized_name"] = normalize_product_name(values["raw_name"])
    if 'unit_price_gross' in columns:
        gross = values.pop('unit_price_gross', None)
        if 'unit_price' not in columns:
            values['unit_price'] = gross
            values['price_basis'] = 'gross'
    return QuoteItem(**values)


def _table(table: Table, candidates: dict[str, set[Any]], lines: list[str]) -> list[QuoteItem]:
    items = []
    columns: dict[str, int] = {}
    gap = 0
    seen = set()
    for word_row in table.rows:
        row = [""] * word_row.grid_cols_before
        for cell in word_row.cells:
            # python-docx repeats a merged cell for each grid position. Keep its
            # first occurrence only, including vertical merges across rows.
            if cell._tc in seen:
                row.append("")
            else:
                seen.add(cell._tc)
                row.append(cell.text)
        nonempty = [text for text in row if text.strip()]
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
        recognized = [field for field, aliases in _HEADERS for text in row if _key(text) in aliases]
        if "raw_name" in recognized and len(recognized) >= 2:
            columns = {}
            continue
        if any(_STOP.match(_key(text)) or _is_label(text) for text in nonempty):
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
        _metadata(nonempty, candidates)
    return items


class DocxParser(BaseDocumentParser):
    def parse(self, source_file: Path) -> QuoteDocument:
        source_file = Path(source_file)
        try:
            # Explicit ownership closes the input stream even if ZIP/XML loading fails.
            with source_file.open("rb") as stream:
                document = Document(stream)
        except (PackageNotFoundError, BadZipFile, SyntaxError, OSError, ValueError, KeyError) as exc:
            raise DocxParseError(f"Не удалось прочитать DOCX-файл: {source_file.name}") from exc
        candidates: dict[str, set[Any]] = {}
        lines: list[str] = []
        items: list[QuoteItem] = []
        pending: str | None = None
        tables_seen = 0
        for block in document.iter_inner_content():
            if isinstance(block, Paragraph):
                # A line break in a paragraph can also separate a label and value.
                for text in block.text.splitlines() or [""]:
                    if not text.strip():
                        pending = None
                        continue
                    lines.append(text)
                    if pending and not _is_label(text):
                        _metadata([pending, text], candidates)
                    _metadata([text], candidates)
                    pending = text if any(_key(text) == _key(label) for _, labels in _LABELS_DOCX for label in labels) else None
            elif isinstance(block, Table):
                tables_seen += 1
                pending = None
                items.extend(_table(block, candidates, lines))
        raw_text = "\n".join(lines)
        candidates["currency"] = _currency(raw_text)
        duration = candidates.pop("delivery_time_text", set())
        candidates.setdefault("delivery_terms", duration)
        metadata = {field: next(iter(values)) for field, values in candidates.items() if len(values) == 1}
        return QuoteDocument(id=str(uuid4()), source_file=source_file.name,
                             items=items, raw_text=raw_text,
                             diagnostics=ExtractionDiagnostics.from_items('docx', items, tables_seen=tables_seen), **metadata)
