import pandas as pd
import pytest

from src.lakehouse.silver.transformation import (
    find_common_batch_id,
    normalize_dataframe,
    transform_dataset,
    validate_dataset,
)


def test_normalize_dataframe_trims_and_standardizes():
    dataframe = pd.DataFrame(
        {
            "email": [" USER@EXAMPLE.COM "],
            "account_type": [" savings "],
            "branch_name": [" Hyderabad Main "],
        }
    )

    result = normalize_dataframe(dataframe)

    assert result.loc[0, "email"] == "user@example.com"
    assert result.loc[0, "account_type"] == "SAVINGS"
    assert result.loc[0, "branch_name"] == "Hyderabad Main"


def test_validate_branches_accepts_valid_records():
    dataframe = pd.DataFrame(
        {
            "branch_id": ["BR001"],
            "branch_name": ["Hyderabad Main"],
            "city": ["Hyderabad"],
            "state": ["Telangana"],
            "ifsc_code": ["SHBK0000001"],
        }
    )

    valid, rejected = validate_dataset("branches", dataframe, {})

    assert len(valid) == 1
    assert rejected.empty


def test_validate_branches_quarantines_duplicate_ids():
    dataframe = pd.DataFrame(
        {
            "branch_id": ["BR001", "BR001"],
            "branch_name": ["Branch One", "Branch Two"],
            "city": ["Hyderabad", "Hyderabad"],
            "state": ["Telangana", "Telangana"],
            "ifsc_code": ["SHBK0000001", "SHBK0000002"],
        }
    )

    valid, rejected = validate_dataset("branches", dataframe, {})

    assert valid.empty
    assert len(rejected) == 2
    assert rejected["quarantine_reason"].str.contains("duplicate_primary_key:branch_id").all()


def test_validate_customers_rejects_invalid_branch():
    dataframe = pd.DataFrame(
        {
            "customer_id": ["CUST001"],
            "first_name": ["Test"],
            "last_name": ["Customer"],
            "email": ["TEST@EXAMPLE.COM"],
            "phone": ["9876543210"],
            "date_of_birth": [pd.Timestamp("1990-01-01")],
            "branch_id": ["BR999"],
        }
    )

    valid, rejected = validate_dataset(
        "customers",
        dataframe,
        {"branches": {"BR001"}},
    )

    assert valid.empty
    assert len(rejected) == 1
    assert "invalid_foreign_key:branch_id->branches" in (rejected.iloc[0]["quarantine_reason"])


def test_validate_accounts_rejects_negative_balance():
    dataframe = pd.DataFrame(
        {
            "account_id": ["ACC001"],
            "account_number": ["5000000000001"],
            "customer_id": ["CUST001"],
            "branch_id": ["BR001"],
            "account_type": ["SAVINGS"],
            "balance": [-100.0],
            "currency": ["INR"],
            "account_status": ["ACTIVE"],
            "opened_at": [pd.Timestamp("2024-01-01")],
        }
    )

    valid, rejected = validate_dataset(
        "accounts",
        dataframe,
        {
            "customers": {"CUST001"},
            "branches": {"BR001"},
        },
    )

    assert valid.empty
    assert len(rejected) == 1
    assert "invalid_non_negative_amount:balance" in (rejected.iloc[0]["quarantine_reason"])


def test_find_common_batch_id(tmp_path):
    for dataset in ["branches", "customers", "accounts", "transactions", "loans", "payments"]:
        for batch in ["batch_001", "batch_002"]:
            (tmp_path / dataset / f"batch_id={batch}").mkdir(
                parents=True,
                exist_ok=True,
            )

    result = find_common_batch_id(tmp_path)

    assert result == "batch_002"


def test_transform_dataset_writes_silver_and_manifest(tmp_path):
    bronze_root = tmp_path / "bronze"
    silver_root = tmp_path / "silver"
    quarantine_root = tmp_path / "quarantine"

    source_directory = bronze_root / "branches" / "batch_id=batch_test"
    source_directory.mkdir(parents=True)

    dataframe = pd.DataFrame(
        {
            "branch_id": ["BR001"],
            "branch_name": [" Hyderabad Main "],
            "city": ["Hyderabad"],
            "state": ["Telangana"],
            "ifsc_code": ["SHBK0000001"],
            "ingestion_batch_id": ["batch_test"],
            "ingested_at": ["2026-12-21T00:00:00+00:00"],
            "source_file": ["branches.parquet"],
            "source_layer": ["raw"],
        }
    )

    dataframe.to_parquet(
        source_directory / "branches.parquet",
        index=False,
    )

    result = transform_dataset(
        dataset_name="branches",
        batch_id="batch_test",
        parent_keys={},
        bronze_root=bronze_root,
        silver_root=silver_root,
        quarantine_root=quarantine_root,
    )

    output_file = silver_root / "branches" / "batch_id=batch_test" / "branches.parquet"
    output = pd.read_parquet(output_file)

    assert result["silver_rows"] == 1
    assert result["quarantine_rows"] == 0
    assert output.loc[0, "branch_name"] == "Hyderabad Main"
    assert (output_file.parent / "manifest.json").exists()


def test_validate_dataset_rejects_missing_required_column():
    dataframe = pd.DataFrame(
        {
            "branch_id": ["BR001"],
            "branch_name": ["Branch One"],
        }
    )

    with pytest.raises(ValueError, match="Required column"):
        validate_dataset("branches", dataframe, {})


def test_find_common_batch_id_uses_injected_storage_provider():
    from unittest.mock import MagicMock

    provider = MagicMock()
    provider.list_directories.side_effect = [
        ["batch_id=batch_001", "batch_id=batch_002"],
        ["batch_id=batch_001", "batch_id=batch_002"],
        ["batch_id=batch_002"],
        ["batch_id=batch_001", "batch_id=batch_002"],
        ["batch_id=batch_002"],
        ["batch_id=batch_001", "batch_id=batch_002"],
    ]

    result = find_common_batch_id(
        "banking/bronze",
        storage_provider=provider,
    )

    assert result == "batch_002"
    assert provider.list_directories.call_count == 6


def test_transform_dataset_supports_injected_storage_provider(tmp_path):
    from src.storage.providers import LocalStorageProvider

    provider = LocalStorageProvider()
    bronze_root = tmp_path / "bronze"
    silver_root = tmp_path / "silver"
    quarantine_root = tmp_path / "quarantine"

    source_file = bronze_root / "branches" / "batch_id=batch_provider" / "branches.parquet"

    dataframe = pd.DataFrame(
        {
            "branch_id": ["BR001"],
            "branch_name": ["Provider Branch"],
            "city": ["Hyderabad"],
            "state": ["Telangana"],
            "ifsc_code": ["SHBK0000001"],
        }
    )

    provider.write_parquet(dataframe, source_file)

    result = transform_dataset(
        dataset_name="branches",
        batch_id="batch_provider",
        parent_keys={},
        bronze_root=bronze_root,
        silver_root=silver_root,
        quarantine_root=quarantine_root,
        storage_provider=provider,
    )

    output_file = silver_root / "branches" / "batch_id=batch_provider" / "branches.parquet"

    output = provider.read_parquet(output_file)
    manifest = provider.read_json(output_file.parent / "manifest.json")

    assert result["silver_rows"] == 1
    assert result["quarantine_rows"] == 0
    assert output.loc[0, "branch_id"] == "BR001"
    assert manifest["batch_id"] == "batch_provider"


def test_transform_dataset_writes_quarantine_using_provider(tmp_path):
    from src.storage.providers import LocalStorageProvider

    provider = LocalStorageProvider()
    bronze_root = tmp_path / "bronze"
    silver_root = tmp_path / "silver"
    quarantine_root = tmp_path / "quarantine"

    source_file = bronze_root / "branches" / "batch_id=batch_quarantine" / "branches.parquet"

    dataframe = pd.DataFrame(
        {
            "branch_id": ["BR001", "BR001"],
            "branch_name": ["Branch One", "Branch Two"],
            "city": ["Hyderabad", "Hyderabad"],
            "state": ["Telangana", "Telangana"],
            "ifsc_code": ["SHBK0000001", "SHBK0000002"],
        }
    )

    provider.write_parquet(dataframe, source_file)

    result = transform_dataset(
        dataset_name="branches",
        batch_id="batch_quarantine",
        parent_keys={},
        bronze_root=bronze_root,
        silver_root=silver_root,
        quarantine_root=quarantine_root,
        storage_provider=provider,
    )

    quarantine_file = (
        quarantine_root / "branches" / "batch_id=batch_quarantine" / "branches.parquet"
    )

    rejected = provider.read_parquet(quarantine_file)

    assert result["silver_rows"] == 0
    assert result["quarantine_rows"] == 2
    assert len(rejected) == 2
    assert rejected["quarantine_reason"].str.contains("duplicate_primary_key:branch_id").all()
