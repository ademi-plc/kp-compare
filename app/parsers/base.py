from abc import ABC, abstractmethod
from pathlib import Path

from app.domain.models import QuoteDocument


class BaseDocumentParser(ABC):
    @abstractmethod
    def parse(self, source_file: Path) -> QuoteDocument:
        """Parse one source document into a normalized quote document."""
        raise NotImplementedError
