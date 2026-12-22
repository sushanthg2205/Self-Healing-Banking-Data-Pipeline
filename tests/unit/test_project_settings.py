from config.settings import (
    BRONZE_DATA_DIR,
    GOLD_DATA_DIR,
    PROJECT_NAME,
    QUARANTINE_DATA_DIR,
    RAW_DATA_DIR,
    RECOVERY_DATA_DIR,
    SILVER_DATA_DIR,
)


def test_project_name():
    assert PROJECT_NAME == "self-healing-banking-data-pipeline"


def test_data_directories_exist():
    directories = [
        RAW_DATA_DIR,
        BRONZE_DATA_DIR,
        SILVER_DATA_DIR,
        GOLD_DATA_DIR,
        QUARANTINE_DATA_DIR,
        RECOVERY_DATA_DIR,
    ]

    for directory in directories:
        assert directory.exists()
        assert directory.is_dir()
