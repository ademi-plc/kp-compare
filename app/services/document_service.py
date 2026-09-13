from pathlib import Path

from app.domain.models import QuoteDocument
from app.parsers.base import BaseDocumentParser
from app.parsers.docx import DocxParser
from app.parsers.pdf import PdfParser
from app.parsers.xlsx import XlsxParser


class DocumentService:
    def parse_document(
        self,
        parser: BaseDocumentParser | Path | str | None = None,
        source_file: Path | None = None,
    ) -> QuoteDocument:
        """Accept an explicit parser (legacy API), or select one for a file path."""
        if isinstance(parser, (Path, str)) and source_file is None:
            source_file, parser = Path(parser), None
        if source_file is None:
            raise ValueError("Не указан путь к документу")
        source_file = Path(source_file)
        if parser is None:
            if source_file.suffix.lower() == ".xlsx":
                parser = XlsxParser()
            elif source_file.suffix.lower() == ".docx":
                parser = DocxParser()
            elif source_file.suffix.lower() == ".pdf":
                parser = PdfParser()
            else:
                raise ValueError(f"Неподдерживаемое расширение документа: {source_file.suffix or '(нет)'}")
        return parser.parse(source_file)
