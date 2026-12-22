"""Tests for Athena application settings."""

import pytest

from config.settings import Settings


def test_athena_settings_have_expected_defaults(monkeypatch):
    monkeypatch.setenv("APP_ENV", "local")
    monkeypatch.delenv("ATHENA_WORKGROUP", raising=False)
    monkeypatch.delenv("ATHENA_RESULTS_LOCATION", raising=False)
    monkeypatch.delenv("ATHENA_CATALOG_NAME", raising=False)

    settings = Settings.from_env()

    assert settings.athena_workgroup == "primary"
    assert settings.athena_results_location is None
    assert settings.athena_catalog_name == "AwsDataCatalog"


def test_athena_settings_load_environment_values(monkeypatch):
    monkeypatch.setenv("APP_ENV", "aws")
    monkeypatch.setenv("ATHENA_WORKGROUP", "banking-workgroup")
    monkeypatch.setenv(
        "ATHENA_RESULTS_LOCATION",
        "s3://banking-test/athena-results/",
    )
    monkeypatch.setenv("ATHENA_CATALOG_NAME", "AwsDataCatalog")

    settings = Settings.from_env()

    assert settings.athena_workgroup == "banking-workgroup"
    assert settings.athena_results_location == "s3://banking-test/athena-results/"
    assert settings.athena_catalog_name == "AwsDataCatalog"


@pytest.mark.parametrize(
    "variable,value,error",
    [
        ("ATHENA_WORKGROUP", " ", "ATHENA_WORKGROUP"),
        ("ATHENA_CATALOG_NAME", " ", "ATHENA_CATALOG_NAME"),
        ("ATHENA_RESULTS_LOCATION", "C:/athena-results", "S3 URI"),
        ("ATHENA_RESULTS_LOCATION", "s3://", "bucket name"),
    ],
)
def test_athena_settings_reject_invalid_values(
    monkeypatch,
    variable,
    value,
    error,
):
    monkeypatch.setenv("APP_ENV", "local")
    monkeypatch.setenv(variable, value)

    with pytest.raises(ValueError, match=error):
        Settings.from_env()
