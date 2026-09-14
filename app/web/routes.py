from pathlib import Path
from hashlib import sha256

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

WEB_DIRECTORY = Path(__file__).resolve().parent
router = APIRouter()


@router.get("/", include_in_schema=False)
def home() -> HTMLResponse:
    html = (WEB_DIRECTORY / 'index.html').read_text(encoding='utf-8')
    for asset in ('app.js', 'styles.css'):
        version = sha256((WEB_DIRECTORY / 'static' / asset).read_bytes()).hexdigest()[:16]
        html = html.replace(f'/static/{asset}', f'/static/{asset}?v={version}')
    return HTMLResponse(html, headers={'Cache-Control': 'no-cache'})
