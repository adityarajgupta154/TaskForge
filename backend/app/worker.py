"""Background worker entrypoint polling queued generation runs."""

import signal
import time
from sqlmodel import Session, select

from app.config import get_settings
from app.db import build_engine, init_db
from app.logging_config import configure_logging, get_logger
from app.models import Run
from app.services.run_manager import RUN_MANAGER

_RUNNING = True


def _stop_handler(_signum: int, _frame: object) -> None:
    global _RUNNING
    _RUNNING = False


def main() -> None:
    """Initialize DB and poll for queued runs."""
    settings = get_settings()
    configure_logging(settings.log_level)
    logger = get_logger(__name__)
    engine = init_db(build_engine(settings.database_url))

    signal.signal(signal.SIGTERM, _stop_handler)
    signal.signal(signal.SIGINT, _stop_handler)
    logger.info("TaskForge worker started")

    while _RUNNING:
        with Session(engine) as session:
            queued = session.exec(select(Run).where(Run.status == "queued").order_by(Run.created_at)).first()
            if queued is not None and not RUN_MANAGER.is_cancelled(queued.id):
                RUN_MANAGER.start_run(run_id=queued.id, engine=engine, settings=settings, async_exec=False)
        time.sleep(2)


if __name__ == "__main__":
    main()
