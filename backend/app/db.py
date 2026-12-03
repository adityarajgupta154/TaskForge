"""Database engine, session management, and schema initialization."""

from collections.abc import Generator
from functools import lru_cache
from pathlib import Path
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlmodel import Session, SQLModel, create_engine

from app.config import get_settings
from app import models  # noqa: F401 - register SQLModel tables


@lru_cache
def _cached_engine(url: str) -> Engine:
    """Create and cache a SQLModel engine for a database URL."""
    connect_args: dict[str, object] = {}
    if url.startswith("sqlite:///"):
        db_path = url.removeprefix("sqlite:///")
        if db_path and db_path != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        connect_args = {"check_same_thread": False}
    return create_engine(url, connect_args=connect_args)


def build_engine(database_url: str | None = None) -> Engine:
    """Return a cached SQLModel engine for the configured or given URL."""
    return _cached_engine(database_url or get_settings().database_url)


def init_db(engine: Engine | None = None) -> Engine:
    """Create all database tables if they do not exist."""
    target_engine = engine or build_engine()
    SQLModel.metadata.create_all(target_engine)
    if target_engine.dialect.name == "sqlite":
        with target_engine.begin() as conn:
            cols = {row[1] for row in conn.execute(text("PRAGMA table_info(llmcall)")).fetchall()}
            if cols and "seed" not in cols:
                conn.execute(text("ALTER TABLE llmcall ADD COLUMN seed INTEGER"))
    return target_engine


def get_session() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a SQLModel Session."""
    engine = build_engine()
    with Session(engine) as session:
        yield session
