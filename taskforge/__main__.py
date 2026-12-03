"""Repository-root entrypoint so `python -m taskforge ...` works from root or backend/."""

from taskforge.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
