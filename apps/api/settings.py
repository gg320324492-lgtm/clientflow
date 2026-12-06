"""Environment-based API settings.

Values come from process environment variables, with an optional local ``.env``
file. Every default here is a fake local placeholder.
"""

from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

from backend.shared.database.urls import DEFAULT_DATABASE_URL


class Settings(BaseSettings):
    """Runtime configuration for the API process."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    environment: Literal["local", "test", "ci", "staging", "production"] = "local"
    database_url: str = DEFAULT_DATABASE_URL
