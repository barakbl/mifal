"""Per-repo env allow-list: names from the main checkout's .env passed to agents and checks (docs/repo-knowledge.md §8).

OWNER: S3. Contract stub.
"""

from __future__ import annotations

from .config import Project
from .schemas import EnvCandidate


def parse_dotenv(text: str) -> dict[str, str]:
    """KEY=VALUE lines; `export KEY=…`; single/double quotes stripped (double: \\n \\" escapes); `#` comments (a `#`
    inside quotes or not preceded by whitespace stays); blank and malformed lines skipped. Last one wins."""
    raise NotImplementedError


def allowed_env(project: Project) -> dict[str, str]:
    """{name: value} for the repo's `env_allow` names: the main checkout's `.env` first, then os.environ."""
    raise NotImplementedError


def env_candidates(project: Project) -> list[EnvCandidate]:
    """Names from .env ∪ profile env notes ∪ allowed names (sorted; values never included)."""
    raise NotImplementedError
