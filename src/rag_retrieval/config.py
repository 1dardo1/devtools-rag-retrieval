"""Settings, read from the environment. Retrieval ADRs 0007, 0010, 0012 and 0014."""

from typing import Literal
from uuid import UUID

from pydantic import SecretStr
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """`REDIS_URL` and `INGESTION_BASE_URL`, both required."""

    redis_url: SecretStr
    ingestion_base_url: str


class QdrantSettings(BaseSettings):
    """`QDRANT_URL`, and `QDRANT_API_KEY` for a cluster. ADR 0012."""

    qdrant_url: str
    qdrant_api_key: SecretStr | None = None


class OllamaSettings(BaseSettings):
    """`OLLAMA_URL`. ADR 0007."""

    ollama_url: str


class CloudflareSettings(BaseSettings):
    """`CLOUDFLARE_ACCOUNT_ID` and `CLOUDFLARE_API_TOKEN`. ADRs 0006 and 0007."""

    cloudflare_account_id: str
    cloudflare_api_token: SecretStr


class QuerySettings(BaseSettings):
    """`QUERY_COLLECTION_ID` and `EMBEDDING_PROVIDER`. ADRs 0007 and 0014."""

    query_collection_id: UUID
    embedding_provider: Literal["cloudflare", "ollama"]
