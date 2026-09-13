from pathlib import Path
from shutil import copyfileobj
from tempfile import TemporaryDirectory
from typing import Annotated, BinaryIO

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from starlette.concurrency import run_in_threadpool

from app.domain.models import QuoteDocument
from app.parsers.xlsx import XlsxParseError
from app.services.document_service import DocumentService


async def _validate_file_part(request: Request) -> None:
    form = await request.form()
    # Multipart parts without a filename are decoded as text, not UploadFile.
    # Leave a missing part to FastAPI's standard required-field validation.
    if isinstance(form.get("file"), str):
        raise HTTPException(status_code=400, detail="Не указано имя файла")


router = APIRouter(prefix="/api/v1/documents", tags=["documents"])


def _parse_upload(stream: BinaryIO, filename: str) -> QuoteDocument:
    # Keep temporary documents within the project; never build a path from filename.
    with TemporaryDirectory(prefix="kp-upload-", dir=Path(__file__).resolve().parents[3]) as directory:
        path = Path(directory) / "document.xlsx"
        with path.open("wb") as destination:
            copyfileobj(stream, destination)
        document = DocumentService().parse_document(source_file=path)
        document.source_file = filename
        return document


@router.post(
    "/parse",
    response_model=QuoteDocument,
    dependencies=[Depends(_validate_file_part)],
    summary="Разобрать коммерческое предложение XLSX",
    responses={
        400: {"description": "Не указано имя файла"},
        415: {"description": "Поддерживаются только файлы .xlsx"},
        422: {"description": "Отсутствует файл или содержимое XLSX некорректно"},
    },
)
async def parse_document(
    file: Annotated[
        UploadFile,
        File(
            description="Коммерческое предложение (.xlsx)",
            json_schema_extra={"format": "binary"},
        ),
    ],
) -> QuoteDocument:
    try:
        filename = file.filename
        if filename is None or not filename.strip():
            raise HTTPException(status_code=400, detail="Не указано имя файла")
        if Path(filename).suffix.lower() != ".xlsx":
            raise HTTPException(status_code=415, detail="Поддерживаются только файлы .xlsx")
        try:
            return await run_in_threadpool(_parse_upload, file.file, filename)
        except XlsxParseError as exc:
            raise HTTPException(
                status_code=422,
                detail="Не удалось прочитать файл: содержимое повреждено или не является XLSX",
            ) from exc
    finally:
        await file.close()
