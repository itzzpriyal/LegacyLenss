from pydantic_settings import BaseSettings
from typing import List


class Settings(BaseSettings):
    ENV: str = "development"
    DATABASE_URL: str = "sqlite:///./legacylens.db"
    REDIS_URL: str = "redis://localhost:6379/0"
    CELERY_BROKER_URL: str = "redis://localhost:6379/0"

    OPENAI_API_KEY: str = ""
    SECRET_KEY: str = "legacylens-secret-key-change-in-production"
    WORKSPACE_DIR: str = "./workspaces"
    MAX_UPLOAD_SIZE_MB: int = 100
    MAX_EXTRACTED_SIZE_MB: int = 250
    MAX_EXTRACTED_FILES: int = 5000
    CORS_ORIGINS: str = "http://localhost:5173,http://localhost:3000,http://127.0.0.1:5173"

    # JWT
    JWT_SECRET_KEY: str = "legacylens-jwt-secret-change-in-production"
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRE_DAYS: int = 7
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    JWT_REFRESH_EXPIRE_DAYS: int = 30

    # Rate Limiting & Worker Concurrency
    RATE_LIMIT_DEFAULT: str = "120/minute"
    MAX_ANALYSIS_CONCURRENCY: int = 4
    ANALYSIS_TIMEOUT_SECONDS: int = 300

    # AI Governance & Cost Controls
    METRICS_ONLY_LLM_MODE: bool = True
    LLM_MAX_TOKENS_PER_PROJECT: int = 150000
    LLM_COST_LIMIT_USD: float = 2.0

    # GitHub Integration
    GITHUB_TOKEN: str = ""
    GITHUB_WEBHOOK_SECRET: str = ""

    # Observability
    OTEL_ENABLED: bool = True
    SERVICE_NAME: str = "legacylens-api"

    @property
    def cors_origins_list(self) -> List[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]

    model_config = {"env_file": ".env", "extra": "ignore"}


settings = Settings()
