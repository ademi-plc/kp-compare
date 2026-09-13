from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.comparison.engine import compare_documents
from app.comparison.models import ComparisonResult
from app.domain.models import QuoteDocument


class ComparisonRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    documents: list[QuoteDocument] = Field(
        min_length=2, description="Минимум два КП с уникальными идентификаторами"
    )

    @field_validator("documents")
    @classmethod
    def unique_document_ids(cls, documents: list[QuoteDocument]) -> list[QuoteDocument]:
        if len({document.id for document in documents}) != len(documents):
            raise ValueError("Идентификаторы документов должны быть уникальными")
        return documents


router = APIRouter(prefix="/api/v1/comparisons", tags=["comparisons"])


@router.post("", response_model=ComparisonResult, summary="Сравнить коммерческие предложения")
def compare_quotes(request: ComparisonRequest) -> ComparisonResult:
    # FastAPI runs synchronous endpoints in its thread pool.
    return compare_documents(request.documents)
