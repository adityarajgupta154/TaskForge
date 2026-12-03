"""FastAPI application entrypoint for Taskboard."""

from fastapi import FastAPI

from app.routers import members, projects, tasks

app = FastAPI(title="Taskboard API", version="0.1.0")

app.include_router(members.router)
app.include_router(projects.router)
app.include_router(tasks.router)


@app.get("/health")
def health() -> dict[str, str]:
    """Return service health status."""
    return {"status": "ok", "service": "taskboard"}
