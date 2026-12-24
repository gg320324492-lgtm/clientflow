"""Alembic migration environment (async engine)."""

import asyncio
from logging.config import fileConfig
from typing import Any

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

import backend.agent.actions.models  # noqa: F401  (registers action proposal audit)
import backend.communication.models  # noqa: F401  (registers communication tables)
import backend.communication.outbound.models  # noqa: F401  (registers outbound pause)
import backend.dsr.models  # noqa: F401  (registers DSR request and audit tables)
import backend.identity.auth.models  # noqa: F401  (registers auth_session)
import backend.identity.models  # noqa: F401  (registers models on Base.metadata)
import backend.integrations.contacts.models  # noqa: F401  (registers crm_contact_record)
import backend.integrations.email.connection.models  # noqa: F401  (registers email tables)
import backend.integrations.highlevel.models  # noqa: F401  (registers highlevel_connection)
import backend.leads.contacts.models  # noqa: F401  (registers contact, contact_identifier)
import backend.leads.domain.models  # noqa: F401  (registers lead, source and activity events)
import backend.leads.intake.models  # noqa: F401  (registers webhook_endpoint)
import backend.leads.intake.outbox  # noqa: F401  (registers outbox_event)
import backend.leads.qualification.models  # noqa: F401  (registers lead_extraction_result)
import backend.leads.qualification.routing_models  # noqa: F401  (registers lead_routing_decision)
import backend.leads.review.models  # noqa: F401  (registers lead_review_resolution)
import backend.maintenance.models  # noqa: F401  (registers retention_purge_audit)
import backend.shared.security.rate_limit_models  # noqa: F401  (registers rate_limit_window)
import backend.workflows.definitions.models  # noqa: F401  (registers workflow_definition)
import backend.workflows.operations.models  # noqa: F401  (registers external_operation)
import backend.workflows.runtime.jobs  # noqa: F401  (registers durable_job)
import backend.workflows.runtime.models  # noqa: F401  (registers workflow_run)
import backend.workflows.stops.models  # noqa: F401  (registers workflow_stop)
from backend.shared.database.base import Base
from backend.shared.database.urls import database_url_from_environment

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def _database_url() -> str:
    return database_url_from_environment()


def run_migrations_offline() -> None:
    context.configure(
        url=_database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    configuration: dict[str, Any] = dict(config.get_section(config.config_ini_section, {}))
    configuration["sqlalchemy.url"] = _database_url()
    connectable = async_engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


def run_migrations_online() -> None:
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
