import pytest
from pydantic import ValidationError

from configs.middleware.cache.redis_config import RedisConfig
from tests.helpers.unit.configs._isolated_settings import InitSettingsOnly


class _IsolatedRedisConfig(InitSettingsOnly, RedisConfig):
    pass


def test_ssl_cert_reqs_default() -> None:
    assert _IsolatedRedisConfig().REDIS_SSL_CERT_REQS == "CERT_NONE"


@pytest.mark.parametrize("value", ["CERT_NONE", "CERT_OPTIONAL", "CERT_REQUIRED"])
def test_ssl_cert_reqs_accepts_valid_values(value: str) -> None:
    assert _IsolatedRedisConfig(REDIS_SSL_CERT_REQS=value).REDIS_SSL_CERT_REQS == value


@pytest.mark.parametrize("value", ["cert_required", "CERT_REQUIRE", "required", ""])
def test_ssl_cert_reqs_rejects_invalid_values(value: str) -> None:
    with pytest.raises(ValidationError):
        _IsolatedRedisConfig(REDIS_SSL_CERT_REQS=value)
