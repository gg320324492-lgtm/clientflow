"""Database foundation: engine, declarative base, readiness probe and migrations.

This package intentionally has no import-time side effects. Domain modules
register their tables against ``Base.metadata``; Alembic imports them in
``migrations/env.py``.
"""
