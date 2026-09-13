from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from starlette.concurrency import run_in_threadpool

from app.api.routes.documents import _parse_upload
from app.parsers.docx import DocxParseError
from app.parsers.pdf import PdfParseError, PdfTextUnavailableError
from app.parsers.xlsx import XlsxParseError
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.comparison.engine import compare_documents
from app.comparison.models import ComparisonResult
from app.api.uploads import LimitedUploadRoute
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


router = APIRouter(prefix="/api/v1/comparisons", tags=["comparisons"], route_class=LimitedUploadRoute)


@router.post("", response_model=ComparisonResult, summary="Сравнить коммерческие предложения")
def compare_quotes(request: ComparisonRequest) -> ComparisonResult:
    # FastAPI runs synchronous endpoints in its thread pool.
    return compare_documents(request.documents)


async def _validate_files_parts(request: Request) -> None:
    form = await request.form()
    if any(isinstance(part, str) for part in form.getlist("files")):
        raise HTTPException(status_code=400, detail="Не указано имя файла")


def _parse_and_compare(files: list[UploadFile]) -> ComparisonResult:
    documents = []
    for file in files:
        try:
            documents.append(_parse_upload(file.file, file.filename))
        except PdfTextUnavailableError as exc:
            raise HTTPException(status_code=422, detail="PDF не содержит извлекаемого текста. OCR пока не поддерживается") from exc
        except (XlsxParseError, DocxParseError, PdfParseError) as exc:
            # Show the source basename only, never a client path or parser details.
            name = Path(file.filename.replace("\\", "/")).name
            raise HTTPException(status_code=422, detail=f"Не удалось прочитать {Path(name).suffix[1:].upper()}-файл: {name}") from exc
    result = compare_documents(documents)
    order = {document.id: index for index, document in enumerate(documents)}
    result.documents.sort(key=lambda document: order[document.id])
    for group in result.matched_items:
        group.offers.sort(key=lambda offer: order[offer.document_id])
    result.unmatched_items.sort(key=lambda offer: order[offer.document_id])
    return result


@router.post(
    "/files", response_model=ComparisonResult,
    dependencies=[Depends(_validate_files_parts)],
    summary="Загрузить и сравнить 2–5 коммерческих предложений XLSX, DOCX или PDF",
    responses={
        400: {"description": "Не указано имя файла"},
        413: {"description": "Лимит 25 MiB на файл"},
        415: {"description": "Поддерживаются только файлы .xlsx, .docx и .pdf"},
        422: {"description": "Требуется 2–5 файлов; каждый должен быть корректным XLSX, DOCX или PDF"},
    },
)
async def compare_files(
    files: Annotated[list[UploadFile], File(
        min_length=2, max_length=5, description="От 2 до 5 файлов .xlsx, .docx или .pdf",
        json_schema_extra={"items": {"type": "string", "format": "binary"}},
    )],
) -> ComparisonResult:
    try:
        for file in files:
            if file.filename is None or not file.filename.strip():
                raise HTTPException(status_code=400, detail="Не указано имя файла")
        for file in files:
            if Path(file.filename).suffix.lower() not in (".xlsx", ".docx", ".pdf"):
                raise HTTPException(status_code=415, detail="Поддерживаются только файлы .xlsx, .docx и .pdf")
        return await run_in_threadpool(_parse_and_compare, files)
    finally:
        for file in files:
            await file.close()
