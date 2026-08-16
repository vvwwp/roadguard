"""Database connection configuration for M1 storage commands."""

from __future__ import annotations

import os

from sqlalchemy import Engine, create_engine
from sqlalchemy.engine import URL

from roadguard.errors import ConfigError


def database_url(explicit: str | None = None) -> str:
    if explicit:
        return explicit
    configured = os.environ.get("ROADGUARD_DATABASE_URL")
    if configured:
        return configured
    try:
        port = int(os.environ.get("ROADGUARD_DB_PORT", "5432"))
    except ValueError as exc:
        raise ConfigError("ROADGUARD_DB_PORT must be an integer") from exc
    url = URL.create(
        "postgresql+psycopg",
        username=os.environ.get("ROADGUARD_DB_USER", "roadguard"),
        password=os.environ.get("ROADGUARD_DB_PASSWORD", "roadguard"),
        host=os.environ.get("ROADGUARD_DB_HOST", "localhost"),
        port=port,
        database=os.environ.get("ROADGUARD_DB_NAME", "roadguard"),
    )
    return url.render_as_string(hide_password=False)


def create_db_engine(explicit_url: str | None = None) -> Engine:
    return create_engine(database_url(explicit_url), pool_pre_ping=True)
