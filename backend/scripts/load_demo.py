"""CLI script to preload precomputed demo tasks into the configured database."""

from sqlmodel import Session

from app.db import build_engine, init_db
from app.services.demo_loader import load_demo_data


def main() -> None:
    """Initialize DB and load demo tasks."""
    engine = init_db(build_engine())
    with Session(engine) as session:
        result = load_demo_data(session)
    print(f"Demo data loaded: {result}")


if __name__ == "__main__":
    main()
