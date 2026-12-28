import hashlib
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.auth.base import AuthenticatedUser
from app.auth.deps import get_current_user
from app.config import settings
from app.log_config import configure_logging
from app.routers.chat import router as chat_router
from app.routers.moderation import router as moderation_router
from app.routers.profile import router as profile_router
from app.routers.submissions import router as submissions_router
from app.startup import validate_production_config


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncGenerator[None, None]:
    configure_logging(settings.log_format)
    validate_production_config()
    yield


app = FastAPI(
    title="EnerTEF AI-driven Recommendation Engine",
    version="0.1.0",
    description="AI-driven service recommendation for the EnerTEF ecosystem.",
    lifespan=lifespan,
)

templates = Jinja2Templates(directory="templates")

app.mount("/static", StaticFiles(directory="app/static"), name="static")

app.include_router(chat_router, prefix="/api")
app.include_router(profile_router, prefix="/api")
app.include_router(submissions_router, prefix="/api")
app.include_router(moderation_router, prefix="/api")


@app.get("/health", tags=["ops"])
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/", response_class=HTMLResponse, tags=["ui"])
async def index(
    request: Request, user: Annotated[AuthenticatedUser | None, Depends(get_current_user)]
) -> HTMLResponse:
    # The page saves the conversation in the browser under this key, one per user, so a second person
    # signing in on the same browser does not see it. Hashed to keep the user id out of browser storage.
    owner = hashlib.sha256(user.sub.encode()).hexdigest()[:16] if user else "guest"
    return templates.TemplateResponse(
        request,
        "index.html",
        {"home_url": settings.home_url, "home_label": settings.home_label, "storage_key": f"enertef-chat:{owner}"},
    )
