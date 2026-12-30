"""Settings, read from the environment. Retrieval ADRs 0007, 0010, 0012 and 0014."""

from typing import Literal
from uuid import UUID

from pydantic import SecretStr, ValidationInfo, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class _FromEnvironment(BaseSettings):
    """An empty variable is a missing one: a secret that is not set arrives empty."""

    model_config = SettingsConfigDict(env_ignore_empty=True)


class Settings(_FromEnvironment):
    """`REDIS_URL` and `INGESTION_BASE_URL`, both required."""

    redis_url: SecretStr
    ingestion_base_url: str


class QdrantSettings(_FromEnvironment):
    """`QDRANT_URL`, and `QDRANT_API_KEY` for a cluster. ADR 0012."""

    qdrant_url: str
    qdrant_api_key: SecretStr | None = None


class OllamaSettings(_FromEnvironment):
    """`OLLAMA_URL`. ADR 0007."""

    ollama_url: str


class CloudflareSettings(_FromEnvironment):
    """`CLOUDFLARE_ACCOUNT_ID` and `CLOUDFLARE_API_TOKEN`. ADRs 0006 and 0007."""

    cloudflare_account_id: str
    cloudflare_api_token: SecretStr


class QuerySettings(_FromEnvironment):
    """`QUERY_COLLECTION_ID`, `EMBEDDING_PROVIDER` and the two keys.

    ADRs 0007 and 0014. Without `QUERY_API_KEY` anyone can ask.
    `QUERY_GUEST_KEY` is for people given a link, with a day's limit of its own.
    `REWRITE_QUESTIONS` searches for the model's rewriting of a question too.
    """

    query_collection_id: UUID
    embedding_provider: Literal["cloudflare", "ollama"]
    query_api_key: SecretStr | None = None
    query_guest_key: SecretStr | None = None
    rewrite_questions: bool = False

    @field_validator("query_api_key", "query_guest_key")
    @classmethod
    def _usable_in_a_header(cls, key: SecretStr | None) -> SecretStr | None:
        value = "" if key is None else key.get_secret_value().strip()
        if not value:
            return None
        if not (value.isascii() and value.isprintable()):
            message = "must be printable ASCII"
            raise ValueError(message)
        return SecretStr(value)

    @field_validator("query_guest_key")
    @classmethod
    def _beside_an_owner_key(
        cls, key: SecretStr | None, info: ValidationInfo
    ) -> SecretStr | None:
        owner = info.data.get("query_api_key")
        if key is None:
            return None
        if owner is None or owner.get_secret_value() == key.get_secret_value():
            message = "needs a different QUERY_API_KEY beside it"
            raise ValueError(message)
        return key
