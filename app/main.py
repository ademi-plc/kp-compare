from fastapi import FastAPI

from app.api.routes.comparisons import router as comparisons_router
from app.api.routes.documents import router as documents_router
from app.api.routes.health import router as health_router

app = FastAPI(title="КП сверка")
app.include_router(health_router)
app.include_router(documents_router)
app.include_router(comparisons_router)
