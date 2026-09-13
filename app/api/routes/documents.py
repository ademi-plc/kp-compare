from pathlib import Path
from shutil import copyfileobj
from tempfile import TemporaryDirectory
from typing import Annotated, BinaryIO

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from starlette.concurrency import run_in_threadpool

from app.api.uploads import LimitedUploadRoute
from app.domain.models import QuoteDocument
from app.parsers.docx import DocxParseError
from app.parsers.pdf import PdfParseError, PdfTextUnavailableError
from app.parsers.xlsx import XlsxParseError
from app.services.document_service import DocumentService


async def _validate_file_part(request: Request) -> None:
    form = await request.form()
    # Multipart parts without a filename are decoded as text, not UploadFile.
    # Leave a missing part to FastAPI's standard required-field validation.
    if isinstance(form.get("file"), str):
        raise HTTPException(status_code=400, detail="Не указано имя файла")


router = APIRouter(prefix="/api/v1/documents", tags=["documents"], route_class=LimitedUploadRoute)


def _parse_upload(stream: BinaryIO, filename: str) -> QuoteDocument:
    # Keep temporary documents within the project; never build a path from filename.
    with TemporaryDirectory(prefix="kp-upload-", dir=Path(__file__).resolve().parents[3]) as directory:
        suffix = Path(filename).suffix.lower()
        if suffix not in (".xlsx", ".docx", ".pdf"):
            raise ValueError("Неподдерживаемый формат файла")
        path = Path(directory) / f"document{suffix}"
        with path.open("wb") as destination:
            copyfileobj(stream, destination)
        document = DocumentService().parse_document(source_file=path)
        document.source_file = filename
        return document


@router.post(
    "/parse",
    response_model=QuoteDocument,
    dependencies=[Depends(_validate_file_part)],
    summary="Разобрать коммерческое предложение XLSX, DOCX или PDF",
    responses={
        400: {"description": "Не указано имя файла"},
        413: {"description": "Лимит 25 MiB на файл"},
        415: {"description": "Поддерживаются только файлы .xlsx, .docx и .pdf"},
        422: {"description": "Отсутствует файл или содержимое XLSX/DOCX/PDF некорректно"},
    },
)
async def parse_document(
    file: Annotated[
        UploadFile,
        File(
            description="Коммерческое предложение (.xlsx, .docx, .pdf)",
            json_schema_extra={"format": "binary"},
        ),
    ],
) -> QuoteDocument:
    try:
        filename = file.filename
        if filename is None or not filename.strip():
            raise HTTPException(status_code=400, detail="Не указано имя файла")
        if Path(filename).suffix.lower() not in (".xlsx", ".docx", ".pdf"):
            raise HTTPException(status_code=415, detail="Поддерживаются только файлы .xlsx, .docx и .pdf")
        try:
            return await run_in_threadpool(_parse_upload, file.file, filename)
        except PdfTextUnavailableError as exc:
            raise HTTPException(status_code=422, detail="PDF не содержит извлекаемого текста. OCR пока не поддерживается") from exc
        except (XlsxParseError, DocxParseError, PdfParseError) as exc:
            raise HTTPException(
                status_code=422,
                detail=f"Не удалось прочитать файл: содержимое повреждено или не является {Path(filename).suffix[1:].upper()}",
            ) from exc
    finally:
        await file.close()
