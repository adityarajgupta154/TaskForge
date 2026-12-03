"""FastAPI entrypoint for TaskForge backend."""

from contextlib import asynccontextmanager
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlmodel import Session, text

from app.config import get_settings
from app.db import get_session, init_db
from app.logging_config import configure_logging, get_logger
from app.routers import analytics, arena, demo, exports, repos, runs, settings as settings_router, tasks

settings = get_settings()
configure_logging(settings.log_level)
logger = get_logger(__name__)

_OPENAPI_TAGS = [
    {"name": "health", "description": "Service and database readiness"},
    {"name": "repos", "description": "Target repository ingestion and AST repo maps"},
    {"name": "runs", "description": "Batch generation runs and live SSE streams"},
    {"name": "tasks", "description": "Task library, inspection, curation, and re-validation"},
    {"name": "arena", "description": "Solver Arena runner, diff grader, and model leaderboard"},
    {"name": "analytics", "description": "Coverage matrices, similarity, diversity, and KPIs"},
    {"name": "exports", "description": "ZIP, SWE-bench JSONL, and Evidence Pack exports"},
    {"name": "demo", "description": "Precomputed demo dataset loader"},
    {"name": "settings", "description": "Masked provider config and validation thresholds"},
]


@asynccontextmanager
async def lifespan(_: FastAPI):
    """Initialize SQLite tables and log startup."""
    init_db()
    logger.info("TaskForge backend initialized", extra={"llm_provider": settings.llm_provider})
    yield


app = FastAPI(
    title="TaskForge API",
    description="Automated Coding Task Factory with deterministic Docker validation and variation analytics.",
    version="0.2.0",
    openapi_tags=_OPENAPI_TAGS,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=list(set(settings.cors_origins + ["http://localhost:3000", "http://127.0.0.1:3000"])),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(HTTPException)
async def http_exception_handler(_: Request, exc: HTTPException) -> JSONResponse:
    """Return consistent JSON error envelope for HTTP errors."""
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": {"code": f"http_{exc.status_code}", "message": str(exc.detail), "details": None}},
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    """Return consistent JSON error envelope for request validation failures."""
    return JSONResponse(
        status_code=422,
        content={"error": {"code": "validation_error", "message": "Invalid request payload.", "details": exc.errors()}},
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(_: Request, exc: Exception) -> JSONResponse:
    """Return safe JSON error envelope for unexpected server errors."""
    logger.error("Unhandled API exception", extra={"error": str(exc)})
    return JSONResponse(
        status_code=500,
        content={"error": {"code": "internal_error", "message": "Internal server error.", "details": None}},
    )


app.include_router(repos.router)
app.include_router(runs.router)
app.include_router(tasks.router)
app.include_router(arena.router)
app.include_router(analytics.router)
app.include_router(exports.router)
app.include_router(demo.router)
app.include_router(settings_router.router)


@app.get("/health", tags=["health"])
def health(session: Session = Depends(get_session)) -> dict[str, str]:
    """Check service and SQLite database readiness."""
    session.exec(text("SELECT 1"))
    return {
        "status": "ok",
        "service": "taskforge-backend",
        "database": "ok",
        "llm_provider": settings.llm_provider,
    }


@app.get("/health/details", tags=["health"])
def health_details(session: Session = Depends(get_session)) -> dict[str, object]:
    """Detailed readiness check for Docker, database, LLM key, and sandbox images with fix hints."""
    import shutil
    import subprocess
    from sqlmodel import select
    from app.models import Repo, Task
    from app.sandbox.base import NODE_SANDBOX_IMAGE, PYTHON_SANDBOX_IMAGE

    cfg = get_settings()
    checks: list[dict[str, str]] = []

    try:
        session.exec(text("SELECT 1"))
        repo_cnt = len(session.exec(select(Repo)).all())
        task_cnt = len(session.exec(select(Task)).all())
        checks.append({
            "name": "Database (SQLite)",
            "status": "ok",
            "detail": f"Connected ({repo_cnt} repos, {task_cnt} tasks)",
            "fix_hint": "",
        })
    except Exception as exc:
        checks.append({
            "name": "Database (SQLite)",
            "status": "error",
            "detail": str(exc)[:160],
            "fix_hint": "Run `cd backend && python -m scripts.init_db` to initialize SQLite.",
        })

    has_key = bool(cfg.llm_api_key and cfg.llm_api_key != "your-api-key-here")
    if cfg.llm_provider == "fake":
        checks.append({
            "name": "LLM Provider",
            "status": "ok",
            "detail": f"Offline fake provider ({cfg.llm_model})",
            "fix_hint": "",
        })
    elif has_key:
        checks.append({
            "name": "LLM Provider",
            "status": "ok",
            "detail": f"{cfg.llm_provider} ({cfg.llm_model}) — API key configured",
            "fix_hint": "",
        })
    else:
        checks.append({
            "name": "LLM Provider",
            "status": "warn",
            "detail": f"{cfg.llm_provider} — LLM_API_KEY not set",
            "fix_hint": "Set LLM_API_KEY in .env or use Load Demo Data on Overview.",
        })

    docker_bin = shutil.which("docker")
    docker_ok = False
    if docker_bin:
        try:
            proc = subprocess.run([docker_bin, "info"], capture_output=True, text=True, timeout=3)
            docker_ok = proc.returncode == 0
        except Exception:
            docker_ok = False
    checks.append({
        "name": "Docker Daemon",
        "status": "ok" if docker_ok else "warn",
        "detail": "Running" if docker_ok else "Docker CLI/daemon unavailable on host",
        "fix_hint": "" if docker_ok else "Start Docker Desktop (or run `make demo` on a Docker host).",
    })

    for label, img, df in [
        ("Python Sandbox Image", PYTHON_SANDBOX_IMAGE, "sandbox/python.Dockerfile"),
        ("Node Sandbox Image", NODE_SANDBOX_IMAGE, "sandbox/node.Dockerfile"),
    ]:
        img_ok = False
        if docker_ok and docker_bin:
            try:
                p = subprocess.run([docker_bin, "image", "inspect", img], capture_output=True, timeout=3)
                img_ok = p.returncode == 0
            except Exception:
                img_ok = False
        checks.append({
            "name": label,
            "status": "ok" if img_ok else "warn",
            "detail": f"{img} ready" if img_ok else f"{img} not built/available",
            "fix_hint": "" if img_ok else f"Run `docker build -t {img} -f {df} sandbox`.",
        })

    overall = "ok" if all(c["status"] == "ok" for c in checks) else "degraded"
    return {"status": overall, "checks": checks}
