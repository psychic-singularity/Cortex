import re

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="CORTEX_", env_file=".env", extra="ignore")

    repository: str = "octocat/Hello-World"
    markdown_paths: list[str] = Field(default_factory=lambda: ["README.md"])
    database_url: str = "postgresql+psycopg://cortex:cortex@127.0.0.1:55432/cortex"
    github_token: SecretStr = SecretStr("")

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
