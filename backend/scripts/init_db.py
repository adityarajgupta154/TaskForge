"""Standalone database initialization script."""

from app.db import init_db
from app.logging_config import configure_logging, get_logger


def main() -> None:
    """Create SQLite tables."""
    configure_logging()
    init_db()
    get_logger(__name__).info("Database schema initialized")


if __name__ == "__main__":
    main()
