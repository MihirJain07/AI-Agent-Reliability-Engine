from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://reliability:reliability@127.0.0.1:5432/reliability"
    llm_provider: Literal["mock", "openai"] = "mock"
    openai_api_key: SecretStr | None = None
    openai_model: str = "gpt-4.1-mini"
    approve_threshold: float = Field(0.80, gt=0, le=1)
    retry_threshold: float = Field(0.50, gt=0, le=1)
    max_retries: int = Field(2, ge=0, le=3)
    max_steps: int = Field(6, ge=1, le=30)
    tool_timeout_seconds: float = Field(2, gt=0, le=60)
    transaction_limit: float = Field(1000, gt=0, allow_inf_nan=False)
    transaction_token: SecretStr | None = None
    allowed_tools: set[str] = {
        "calculator", "financial_lookup", "document_search", "database_lookup",
        "simulate_transaction",
    }

    @model_validator(mode="after")
    def check_thresholds(self) -> "Settings":
        if self.retry_threshold >= self.approve_threshold:
            raise ValueError("retry_threshold must be lower than approve_threshold")
        return self
