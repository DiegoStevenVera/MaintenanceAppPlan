import os
from pathlib import Path
from uuid import UUID

from pydantic import AnyHttpUrl, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


BACKEND_ROOT = Path(__file__).resolve().parents[2]


def _environment_file() -> Path:
    configured_path = Path(
        os.environ.get("APP_ENV_FILE", "environments/local/.env")
    )
    return (
        configured_path
        if configured_path.is_absolute()
        else BACKEND_ROOT / configured_path
    )


class Settings(BaseSettings):
    app_name: str = "MaintenanceApp API"
    environment: str = "local"
    preventive_ats_required: bool = False
    preventive_training_required: bool = True
    api_v1_prefix: str = "/api/v1"
    backend_cors_origins: str = ""
    repository_backend: str = "seed"
    postgres_db: str = "maintenance_app"
    postgres_user: str = "maintenance_user"
    postgres_password: str = "maintenance_password"
    postgres_host: str = "localhost"
    postgres_port: int = 5432
    jwt_secret_key: str = "change-this-local-development-secret"
    jwt_issuer: str = "maintenance-app"
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 7
    attachment_storage_path: str = "storage/attachments"
    attachment_max_bytes: int = 10_000_000
    report_storage_path: str = "storage/reports"
    report_logo_path: str = "assets/Hitachi-Logo-v2.png"
    calibration_report_file_prefix: str = "Report_Calibration"
    ats_line_data_path: str = "data/ats_line/dc_sys_source.sqlite3"
    ollama_base_url: AnyHttpUrl | None = None
    ollama_chat_model: str = "gemma4:12b-it-q4_K_M"
    ollama_chat_concurrency: int = Field(default=1, ge=1, le=8)
    ollama_chat_max_output_tokens: int = Field(default=1536, ge=256, le=4096)
    ollama_chat_timeout_seconds: int = Field(default=120, ge=5, le=600)
    chat_knowledge_path: Path = BACKEND_ROOT / "storage/chat-knowledge"
    chat_system_prompt_path: Path = BACKEND_ROOT / "config/chat/system.md"
    chat_agent_profile_path: Path = BACKEND_ROOT / "config/chat/agent-profile.md"
    chat_query_planner_path: Path = BACKEND_ROOT / "config/chat/query-planner.md"
    chat_knowledge_roles: str = "ADMINISTRATOR"
    chat_report_area_subsystems: dict[UUID, list[UUID]] = Field(default_factory=dict)
    chat_embedding_model: str = "qwen3-embedding:4b"
    chat_retrieval_top_k: int = Field(default=5, ge=1, le=8)
    chat_retrieval_min_similarity: float = Field(default=0.50, ge=0, le=1)

    @property
    def resolved_database_url(self) -> str:
        return (
            "postgresql+asyncpg://"
            f"{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def resolved_attachment_root(self) -> Path:
        path = Path(self.attachment_storage_path)
        return path if path.is_absolute() else BACKEND_ROOT / path

    @property
    def resolved_report_root(self) -> Path:
        path = Path(self.report_storage_path)
        return path if path.is_absolute() else BACKEND_ROOT / path

    @property
    def resolved_report_logo(self) -> Path:
        path = Path(self.report_logo_path)
        return path if path.is_absolute() else BACKEND_ROOT / path

    @property
    def resolved_ats_line_data(self) -> Path:
        path = Path(self.ats_line_data_path)
        return path if path.is_absolute() else BACKEND_ROOT / path

    model_config = SettingsConfigDict(
        env_file=_environment_file(),
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
