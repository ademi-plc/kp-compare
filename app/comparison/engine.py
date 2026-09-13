from dataclasses import dataclass

from app.domain.models import QuoteDocument


@dataclass(frozen=True, slots=True)
class ComparisonResult:
    left: QuoteDocument
    right: QuoteDocument


class ComparisonEngine:
    def compare(self, left: QuoteDocument, right: QuoteDocument) -> ComparisonResult:
        """Create a comparison result; detailed rules are added in a later stage."""
        return ComparisonResult(left=left, right=right)
