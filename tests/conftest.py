import pytest

from spark.session import get_spark


@pytest.fixture(scope="session")
def spark():
    s = get_spark("tests", shuffle_partitions=2)
    yield s
    s.stop()
