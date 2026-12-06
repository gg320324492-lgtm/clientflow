"""Database URL resolution shared by the API process and Alembic."""

import os

# Matches infra/compose/docker-compose.yml. Fake credentials for local use only.
DEFAULT_DATABASE_URL = (
    "postgresql+asyncpg://clientflow:clientflow_local_only@localhost:5432/clientflow"
)


def database_url_from_environment() -> str:
    """Return ``DATABASE_URL``, or the local Compose default when unset."""
    return os.environ.get("DATABASE_URL", DEFAULT_DATABASE_URL)
