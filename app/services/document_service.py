from pathlib import Path

from app.domain.models import QuoteDocument
from app.parsers.base import BaseDocumentParser


class DocumentService:
    def parse_document(
        self,
        parser: BaseDocumentParser,
        source_file: Path,
    ) -> QuoteDocument:
        return parser.parse(source_file)
