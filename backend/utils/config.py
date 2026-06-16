"""
Application configuration using pydantic-settings.
Reads from environment variables or .env file.
"""
from functools import lru_cache
from typing import Literal
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ─── Database ───────────────────────────────────────────
    db_host: str = "localhost"
    db_port: int = 5432
    db_name: str = "insurance_db"
    db_user: str = "insurance_readonly"
    db_password: str = "readonlypass123"
    db_pool_size: int = 10
    db_max_overflow: int = 20

    @property
    def database_url(self) -> str:
        return (
            f"postgresql+asyncpg://{self.db_user}:{self.db_password}"
            f"@{self.db_host}:{self.db_port}/{self.db_name}"
        )

    @property
    def database_url_sync(self) -> str:
        return (
            f"postgresql://{self.db_user}:{self.db_password}"
            f"@{self.db_host}:{self.db_port}/{self.db_name}"
        )

    # ─── LLM ────────────────────────────────────────────────
    llm_provider: Literal["openai", "anthropic", "nvidia_nim", "gemini"] = "gemini"
    llm_model: str = "gemini-3.5-flash"

    openai_api_key: str = ""
    anthropic_api_key: str = ""
    nvidia_api_key: str = ""
    nvidia_base_url: str = "https://integrate.api.nvidia.com/v1"
    gemini_api_key: str = ""

    # ─── Embeddings ─────────────────────────────────────────
    embedding_model: str = "models/text-embedding-004"
    embedding_dimension: int = 768

    # ─── RAG ────────────────────────────────────────────────
    schema_index_path: str = "./data/faiss/schema_index"
    glossary_index_path: str = "./data/faiss/glossary_index"
    top_k_tables: int = 5
    top_k_glossary: int = 3

    # ─── Safety ─────────────────────────────────────────────
    query_timeout_seconds: int = 30
    max_rows_returned: int = 10_000

    # ─── App ────────────────────────────────────────────────
    app_env: str = "development"
    log_level: str = "INFO"
    allowed_origins: str = "http://localhost:8501"


@lru_cache
def get_settings() -> Settings:
    """Cached settings instance — call this everywhere."""
    return Settings()