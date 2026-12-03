"""Allow `python -m taskforge ...` invocation."""

from taskforge.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
