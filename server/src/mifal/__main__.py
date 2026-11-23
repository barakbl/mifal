"""`python -m mifal ...`: the CLI without needing `mifal` on PATH (agents use it for `brain search`)."""

from .cli import app

if __name__ == "__main__":
    app()
