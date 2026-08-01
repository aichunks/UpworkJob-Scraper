from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.database import SessionLocal, init_db
from app.routers import auth, jobs, keywords
from app.services.keywords import seed_default_keywords

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    db = SessionLocal()
    try:
        seed_default_keywords(db)
    finally:
        db.close()
    yield


app = FastAPI(
    title="Upwork Job Scraper",
    description="Search Upwork jobs by keywords, store locally, and browse with sorting.",
    version="1.0.0",
    lifespan=lifespan,
)

app.include_router(auth.router)
app.include_router(jobs.router)
app.include_router(keywords.router)

if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/")
def index():
    index_file = STATIC_DIR / "index.html"
    if index_file.exists():
        return FileResponse(index_file)
    return {"message": "Upwork Job Scraper API", "docs": "/docs"}


@app.get("/bids")
def bids_page():
    """Bid tracker: search jobs and record what happened after each proposal."""
    page = STATIC_DIR / "bids.html"
    if page.exists():
        return FileResponse(page)
    return {"message": "bids.html not found"}


@app.get("/api/health")
def health():
    return {"status": "ok"}
