import pytest

from config.settings import PROJECT_ROOT, Settings, get_settings


def test_default_configuration_is_local(monkeypatch):
    monkeypatch.setenv("APP_ENV", "local")
    monkeypatch.delenv("AWS_PROFILE", raising=False)
    monkeypatch.delenv("S3_BUCKET_NAME", raising=False)
    monkeypatch.delenv("BEDROCK_MODEL_ID", raising=False)

    settings = Settings.from_env()

    assert settings.app_env == "local"
    assert settings.aws_region == "ap-south-1"
    assert settings.aws_profile is None
    assert settings.s3_bucket_name is None
    assert settings.bedrock_model_id is None


def test_configuration_loads_aws_values(monkeypatch):
    monkeypatch.setenv("APP_ENV", "aws")
    monkeypatch.setenv("AWS_REGION", "ap-south-1")
    monkeypatch.setenv("AWS_PROFILE", "banking-dev")
    monkeypatch.setenv("S3_BUCKET_NAME", "banking-data-lake-example")
    monkeypatch.setenv("GLUE_DATABASE_NAME", "banking_lakehouse")
    monkeypatch.setenv("BEDROCK_MODEL_ID", "example-model-id")
    monkeypatch.setenv("BEDROCK_REGION", "us-east-1")

    settings = Settings.from_env()

    assert settings.app_env == "aws"
    assert settings.aws_profile == "banking-dev"
    assert settings.s3_bucket_name == "banking-data-lake-example"
    assert settings.glue_database_name == "banking_lakehouse"
    assert settings.bedrock_model_id == "example-model-id"
    assert settings.bedrock_region == "us-east-1"


def test_invalid_app_environment_is_rejected(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")

    with pytest.raises(ValueError, match="APP_ENV"):
        Settings.from_env()


def test_invalid_log_level_is_rejected(monkeypatch):
    monkeypatch.setenv("LOG_LEVEL", "VERBOSE")

    with pytest.raises(ValueError, match="LOG_LEVEL"):
        Settings.from_env()


def test_empty_aws_region_is_rejected(monkeypatch):
    monkeypatch.setenv("AWS_REGION", "")

    with pytest.raises(ValueError, match="AWS_REGION"):
        Settings.from_env()


def test_empty_bedrock_region_is_rejected(monkeypatch):
    monkeypatch.setenv("BEDROCK_REGION", "")

    with pytest.raises(ValueError, match="BEDROCK_REGION"):
        Settings.from_env()


def test_empty_project_name_is_rejected(monkeypatch):
    monkeypatch.setenv("PROJECT_NAME", "")

    with pytest.raises(ValueError, match="PROJECT_NAME"):
        Settings.from_env()


def test_empty_glue_database_name_is_rejected(monkeypatch):
    monkeypatch.setenv("GLUE_DATABASE_NAME", "")

    with pytest.raises(ValueError, match="GLUE_DATABASE_NAME"):
        Settings.from_env()


def test_get_settings_returns_settings_instance():
    settings = get_settings()

    assert isinstance(settings, Settings)


def test_project_root_is_available():
    assert PROJECT_ROOT.exists()
    assert (PROJECT_ROOT / "config").is_dir()
