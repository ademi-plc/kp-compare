from pathlib import Path

from app.domain.models import QuoteDocument
from app.parsers.base import BaseDocumentParser


class XlsxParser(BaseDocumentParser):
    def parse(self, source_file: Path) -> QuoteDocument:
        raise NotImplementedError("XLSX parsing is not implemented yet")
