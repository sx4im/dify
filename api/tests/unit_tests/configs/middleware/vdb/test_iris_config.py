import pytest
from pydantic import ValidationError

from configs.middleware.vdb.iris_config import IrisVectorConfig
from tests.helpers.unit.configs._isolated_settings import InitSettingsOnly


class _IsolatedIrisVectorConfig(InitSettingsOnly, IrisVectorConfig):
    pass


def test_pool_bounds_compare_as_integers() -> None:
    config = _IsolatedIrisVectorConfig(IRIS_MIN_CONNECTION="3", IRIS_MAX_CONNECTION="10")

    assert config.IRIS_MIN_CONNECTION == 3
    assert config.IRIS_MAX_CONNECTION == 10


def test_pool_bounds_reject_min_above_max() -> None:
    with pytest.raises(ValidationError, match="IRIS_MIN_CONNECTION must be less than or equal"):
        _IsolatedIrisVectorConfig(IRIS_MIN_CONNECTION="10", IRIS_MAX_CONNECTION="3")


def test_pool_bound_against_default() -> None:
    config = _IsolatedIrisVectorConfig(IRIS_MIN_CONNECTION="2")

    assert config.IRIS_MIN_CONNECTION == 2
    assert config.IRIS_MAX_CONNECTION == 3
