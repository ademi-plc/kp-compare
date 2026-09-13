from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import FileResponse

WEB_DIRECTORY = Path(__file__).resolve().parent
router = APIRouter()


@router.get("/", include_in_schema=False)
def home() -> FileResponse:
    return FileResponse(WEB_DIRECTORY / "index.html", media_type="text/html")
