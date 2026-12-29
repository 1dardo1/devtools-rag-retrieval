"""The consumer's settings, read from the environment. Retrieval ADR 0010."""

from pydantic import SecretStr
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """`REDIS_URL` and `INGESTION_BASE_URL`, both required."""

    redis_url: SecretStr
    ingestion_base_url: str
