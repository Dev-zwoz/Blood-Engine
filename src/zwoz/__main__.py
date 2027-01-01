"""Allow `python -m zwoz ...` as an alternative to the `zwoz` command."""

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
