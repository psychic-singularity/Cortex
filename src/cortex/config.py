import re
from typing import Literal
from urllib.parse import urlparse

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="CORTEX_", env_file=".env", extra="ignore")

    repository: str = "octocat/Hello-World"
    markdown_paths: list[str] = Field(default_factory=lambda: ["README.md"])
    database_url: str = "postgresql+psycopg://cortex:cortex@127.0.0.1:55432/cortex"
    github_token: SecretStr = SecretStr("")

    embedding_provider: Literal["none", "deterministic", "openai_compatible"] = "none"
    embedding_model: str = "hash-v1"
    embedding_index_namespace: str = Field(default="", max_length=32, pattern=r"^[A-Za-z0-9_.-]*$")
    embedding_dimensions: int = Field(default=128, ge=8, le=4096)
    embedding_base_url: str = "https://api.openai.com/v1"
    embedding_api_key: SecretStr = SecretStr("")
    embedding_batch_size: int = Field(default=32, ge=1, le=256)

    llm_provider: Literal["none", "openai_compatible"] = "none"
    llm_model: str = "gpt-4o-mini"
    llm_base_url: str = "https://api.openai.com/v1"
    llm_api_key: SecretStr = SecretStr("")

    retrieval_top_k: int = Field(default=8, ge=1, le=50)

    @field_validator("repository")
    @classmethod
    def valid_repository(cls, value: str) -> str:
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", value):
            raise ValueError("repository must be owner/name")
        return value.lower()

    @field_validator("markdown_paths")
    @classmethod
    def valid_paths(cls, paths: list[str]) -> list[str]:
        if any(
            not p.lower().endswith(".md")
            or p.startswith("/")
            or "\\" in p
            or any(part in {"", ".", ".."} for part in p.split("/"))
            for p in paths
        ):
            raise ValueError("use repository-relative Markdown paths without traversal")
        return list(dict.fromkeys(paths))

    @field_validator("embedding_model", "llm_model")
    @classmethod
    def non_empty_model(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("model identifier must not be empty")
        return stripped

    @field_validator("embedding_base_url", "llm_base_url")
    @classmethod
    def valid_http_url(cls, value: str) -> str:
        parsed = urlparse(value.strip())
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("base URL must be an http(s) URL")
        return value.strip().rstrip("/")
