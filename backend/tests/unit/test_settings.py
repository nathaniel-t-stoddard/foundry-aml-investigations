import pytest
from pydantic import SecretStr, ValidationError

from app.core.config import DEV_JWT_SECRET, Settings


def test_short_or_empty_secret_rejected() -> None:
    with pytest.raises(ValidationError, match="at least 32"):
        Settings(jwt_secret=SecretStr(""))


def test_dev_secret_rejected_in_production() -> None:
    with pytest.raises(ValidationError, match="production"):
        Settings(environment="production", jwt_secret=SecretStr(DEV_JWT_SECRET))
    assert Settings(environment="production", jwt_secret=SecretStr("x" * 48)).environment == "production"


def test_local_defaults_are_valid() -> None:
    assert Settings().jwt_secret.get_secret_value() == DEV_JWT_SECRET
