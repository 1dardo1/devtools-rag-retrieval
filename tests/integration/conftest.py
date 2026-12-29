"""A real Redis and Qdrant, started by the tests themselves."""

from collections.abc import Iterator

import pytest
import redis
from testcontainers.community.qdrant import QdrantContainer
from testcontainers.community.redis import RedisContainer


@pytest.fixture(scope="session")
def redis_url() -> Iterator[str]:
    with RedisContainer("redis:7") as container:
        host = container.get_container_host_ip()
        port = container.get_exposed_port(6379)
        yield f"redis://{host}:{port}/0"


@pytest.fixture
def client(redis_url: str) -> Iterator[redis.Redis]:
    with redis.Redis.from_url(redis_url) as connection:
        connection.flushall()
        yield connection


# The oldest version with BM25 on a text index, which ADR 0012 needs. To be moved
# to the cluster's version once there is a cluster.
_QDRANT_IMAGE = "qdrant/qdrant:v1.20.4"


@pytest.fixture(scope="session")
def qdrant_url() -> Iterator[str]:
    with QdrantContainer(_QDRANT_IMAGE) as container:
        host = container.get_container_host_ip()
        port = container.get_exposed_port(6333)
        yield f"http://{host}:{port}"
