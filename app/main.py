from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.api.routes.comparisons import router as comparisons_router
from app.api.routes.documents import router as documents_router
from app.api.routes.health import router as health_router

from app.web.routes import WEB_DIRECTORY, router as web_router

app = FastAPI(title="КП сверка")
app.include_router(health_router)
app.include_router(documents_router)
app.include_router(comparisons_router)
app.include_router(web_router)
app.mount("/static", StaticFiles(directory=WEB_DIRECTORY / "static"), name="static")
