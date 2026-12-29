"""Settings, read from the environment. Retrieval ADRs 0007, 0010 and 0012."""

from pydantic import SecretStr
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """`REDIS_URL` and `INGESTION_BASE_URL`, both required."""

    redis_url: SecretStr
    ingestion_base_url: str


class QdrantSettings(BaseSettings):
    """`QDRANT_URL`, and `QDRANT_API_KEY` for a cluster. ADR 0012.

    Nothing reads them yet: the consumer's command does not wire the store.
    """

    qdrant_url: str
    qdrant_api_key: SecretStr | None = None


class OllamaSettings(BaseSettings):
    """`OLLAMA_URL`. ADR 0007. Nothing reads it yet."""

    ollama_url: str
