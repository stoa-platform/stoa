import pytest
from sqlalchemy.engine import make_url

from control_plane.config import Settings


@pytest.mark.parametrize("host", ["::1", "2001:db8::1"])
@pytest.mark.parametrize("url_property", ["database_url", "database_url_sync"])
def test_regression_cab_3205_ipv6_host_and_port(host: str, url_property: str) -> None:
    settings = Settings(db_host=host, db_port=5432)

    url = make_url(getattr(settings, url_property))

    assert url.host == host
    assert url.port == 5432


@pytest.mark.parametrize("host", ["[::1]", "localhost", "db.local", "127.0.0.1"])
def test_regression_cab_3205_valid_url_hosts_unchanged(host: str) -> None:
    settings = Settings(
        db_host=host, db_port=5432, db_user="user", db_password="pass", db_name="db"
    )

    assert settings.database_url == f"postgresql+asyncpg://user:pass@{host}:5432/db"
    assert settings.database_url_sync == f"postgresql://user:pass@{host}:5432/db"
