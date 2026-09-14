"""Text-layer PDF extraction; no OCR or inferred numeric values."""
from pathlib import Path
from typing import Any
from uuid import uuid4

import pymupdf

from app.domain.models import QuoteDocument, QuoteItem, ExtractionDiagnostics
from app.parsers.base import BaseDocumentParser
from app.parsers.docx import _LABELS_DOCX, _columns, _is_label, _item, _metadata
from app.parsers.xlsx import _HEADERS, _STOP, _currency, _key


class PdfParseError(ValueError):
    """Unreadable or encrypted PDF."""


class PdfTextUnavailableError(PdfParseError):
    """No extractable text; OCR is deliberately unsupported."""


def _consume(row: list[str], columns: dict[str, int], candidates: dict[str, set[Any]]) -> tuple[QuoteItem | None, dict[str, int]]:
    header = _columns(row)
    if header:
        return None, header
    recognized = [field for field, aliases in _HEADERS for text in row if _key(text) in aliases]
    if "raw_name" in recognized and len(recognized) >= 2:
        return None, {}
    if any(_STOP.match(_key(text)) or _is_label(text) for text in row if text.strip()):
        _metadata(row, candidates)
        return None, {}
    item = _item(row, columns) if columns else None
    if item is None:
        _metadata(row, candidates)
    return item, columns


def _word_rows(page: pymupdf.Page, excluded: list[pymupdf.Rect]) -> list[list[tuple]]:
    rows: list[list[tuple]] = []
    for word in sorted(page.get_text("words", sort=True), key=lambda w: (w[1], w[0])):
        if any(rect.contains(pymupdf.Point((word[0] + word[2]) / 2, (word[1] + word[3]) / 2)) for rect in excluded):
            continue
        if not rows or abs(rows[-1][0][1] - word[1]) > 3:
            rows.append([])
        rows[-1].append(word)
    return [sorted(row, key=lambda w: w[0]) for row in rows]


def _fallback(page: pymupdf.Page, excluded: list[pymupdf.Rect], candidates: dict[str, set[Any]],
              layout: tuple[list[float], dict[str, int]] | None) -> tuple[list[QuoteItem], tuple | None]:
    items = []
    misses = 0
    previous_y: float | None = None
    pending: str | None = None
    for words in _word_rows(page, excluded):
        chunks: list[str] = []
        starts: list[float] = []
        end = -100.0
        for word in words:
            if word[0] - end > 12:
                starts.append(word[0])
                chunks.append(word[4])
            else:
                chunks[-1] += " " + word[4]
            end = word[2]
        text = " ".join(word[4] for word in words)
        if pending and not _is_label(text) and previous_y is not None and words[0][1] - previous_y <= 30:
            _metadata([pending, text], candidates)
        pending = text if any(_key(text) == _key(label) for _, labels in _LABELS_DOCX for label in labels) else None
        header = _columns(chunks)
        if header:
            layout, misses = (starts, header), 0
            previous_y = words[0][1]
            continue
        if previous_y is not None and words[0][1] - previous_y > 60:
            layout = None
        previous_y = words[0][1]
        if layout:
            anchors, columns = layout
            row = [""] * len(anchors)
            ambiguous = False
            for word in words:
                indices = [i for i, start in enumerate(anchors) if word[0] >= start - 3]
                if not indices:
                    ambiguous = True
                    break
                i = indices[-1]
                if i + 1 < len(anchors) and word[2] > anchors[i + 1] - 3:
                    ambiguous = True
                    break
                row[i] = (row[i] + " " + word[4]).strip()
            if not ambiguous:
                item, remaining = _consume(row, columns, candidates)
                if not remaining:
                    layout = None
                if item:
                    items.append(item)
                    misses = 0
                    continue
            misses += 1
            if misses >= 2:
                layout = None
        _metadata(chunks, candidates)
    return items, layout


class PdfParser(BaseDocumentParser):
    def parse(self, source_file: Path) -> QuoteDocument:
        source_file = Path(source_file)
        try:
            with pymupdf.open(source_file) as document:
                if not document.is_pdf or document.needs_pass:
                    raise PdfParseError("PDF недоступен для чтения или защищён паролем")
                candidates: dict[str, set[Any]] = {}
                items: list[QuoteItem] = []
                pages = []
                pages_with_text = 0
                layout = None
                for number, page in enumerate(document, 1):
                    text = page.get_text("text", sort=True)
                    pages_with_text += int(bool(text.strip()))
                    pages.append(f"[Page {number}]\n{text}")
                    excluded = []
                    finder = page.find_tables()
                    for table in finder.tables if finder is not None else []:
                        columns: dict[str, int] = {}
                        misses = 0
                        for cells in table.extract():
                            row = [cell or "" for cell in cells]
                            item, columns = _consume(row, columns, candidates)
                            if item:
                                items.append(item)
                                misses = 0
                            elif not _columns(row):
                                misses += 1
                                if misses > 2:
                                    columns = {}
                        excluded.append(pymupdf.Rect(table.bbox))
                    if excluded:
                        layout = None
                    found, layout = _fallback(page, excluded, candidates, layout)
                    items.extend(found)
                if not pages_with_text:
                    raise PdfTextUnavailableError("PDF не содержит извлекаемого текста. OCR пока не поддерживается")
                raw_text = "\n".join(pages)
                candidates["currency"] = _currency(raw_text)
                candidates.setdefault("delivery_terms", candidates.pop("delivery_time_text", set()))
                metadata = {field: next(iter(values)) for field, values in candidates.items() if len(values) == 1}
                return QuoteDocument(id=str(uuid4()), source_file=source_file.name, raw_text=raw_text,
                                     items=items, diagnostics=ExtractionDiagnostics.from_items(
                                         'pdf', items, pages_total=len(pages), pages_with_text=pages_with_text), **metadata)
        except (pymupdf.FileDataError, pymupdf.EmptyFileError, pymupdf.mupdf.FzErrorBase, OSError) as exc:
            raise PdfParseError(f"Не удалось прочитать PDF-файл: {source_file.name}") from exc
