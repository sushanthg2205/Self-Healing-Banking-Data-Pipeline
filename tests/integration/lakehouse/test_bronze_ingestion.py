import json

import pandas as pd
import pytest

from src.lakehouse.bronze.ingestion import (
    create_batch_id,
    ingest_dataset,
)
from src.storage.providers import LocalStorageProvider


@pytest.fixture
def sample_lakehouse(tmp_path):
    raw_root = tmp_path / "raw"
    bronze_root = tmp_path / "bronze"

    source_directory = raw_root / "branches"
    source_directory.mkdir(parents=True)

    source_dataframe = pd.DataFrame(
        {
            "branch_id": ["BR00001", "BR00002"],
            "branch_name": ["Hyderabad Main", "Bengaluru Main"],
            "city": ["Hyderabad", "Bengaluru"],
        }
    )

    source_dataframe.to_parquet(
        source_directory / "branches.parquet",
        index=False,
    )

    return raw_root, bronze_root, source_dataframe


def test_create_batch_id_is_unique():
    first_batch = create_batch_id()
    second_batch = create_batch_id()

    assert first_batch.startswith("batch_")
    assert second_batch.startswith("batch_")
    assert first_batch != second_batch


def test_ingest_dataset_adds_bronze_metadata(sample_lakehouse):
    raw_root, bronze_root, source_dataframe = sample_lakehouse

    result = ingest_dataset(
        dataset_name="branches",
        batch_id="batch_test_001",
        raw_root=raw_root,
        bronze_root=bronze_root,
    )

    output_file = bronze_root / "branches" / "batch_id=batch_test_001" / "branches.parquet"

    bronze_dataframe = pd.read_parquet(output_file)

    assert result["dataset_name"] == "branches"
    assert result["batch_id"] == "batch_test_001"
    assert result["row_count"] == 2
    assert len(bronze_dataframe) == 2

    assert "ingestion_batch_id" in bronze_dataframe.columns
    assert "ingested_at" in bronze_dataframe.columns
    assert "source_file" in bronze_dataframe.columns
    assert "source_layer" in bronze_dataframe.columns

    assert bronze_dataframe["ingestion_batch_id"].eq("batch_test_001").all()
    assert bronze_dataframe["source_file"].eq("branches.parquet").all()
    assert bronze_dataframe["source_layer"].eq("raw").all()

    pd.testing.assert_frame_equal(
        bronze_dataframe[source_dataframe.columns],
        source_dataframe,
    )


def test_ingest_dataset_creates_manifest(sample_lakehouse):
    raw_root, bronze_root, _ = sample_lakehouse

    ingest_dataset(
        dataset_name="branches",
        batch_id="batch_test_002",
        raw_root=raw_root,
        bronze_root=bronze_root,
    )

    manifest_file = bronze_root / "branches" / "batch_id=batch_test_002" / "manifest.json"

    manifest = json.loads(manifest_file.read_text(encoding="utf-8"))

    assert manifest["dataset_name"] == "branches"
    assert manifest["batch_id"] == "batch_test_002"
    assert manifest["row_count"] == 2
    assert manifest["format"] == "parquet"


def test_ingest_dataset_rejects_unknown_dataset():
    with pytest.raises(ValueError, match="Unknown banking dataset"):
        ingest_dataset(
            dataset_name="unknown_dataset",
            batch_id="batch_test_003",
        )


def test_ingest_dataset_rejects_missing_raw_file(tmp_path):
    raw_root = tmp_path / "raw"
    bronze_root = tmp_path / "bronze"

    with pytest.raises(FileNotFoundError, match="Raw dataset not found"):
        ingest_dataset(
            dataset_name="branches",
            batch_id="batch_test_004",
            raw_root=raw_root,
            bronze_root=bronze_root,
        )


def test_ingest_dataset_preserves_separate_batches(sample_lakehouse):
    raw_root, bronze_root, _ = sample_lakehouse

    first = ingest_dataset(
        "branches",
        "batch_test_005",
        raw_root,
        bronze_root,
    )
    second = ingest_dataset(
        "branches",
        "batch_test_006",
        raw_root,
        bronze_root,
    )

    assert first["output_file"] != second["output_file"]
    assert (bronze_root / "branches" / "batch_id=batch_test_005").exists()
    assert (bronze_root / "branches" / "batch_id=batch_test_006").exists()


def test_ingest_dataset_supports_injected_storage_provider(sample_lakehouse):
    raw_root, bronze_root, source_dataframe = sample_lakehouse
    provider = LocalStorageProvider()

    result = ingest_dataset(
        dataset_name="branches",
        batch_id="batch_test_provider",
        raw_root=raw_root,
        bronze_root=bronze_root,
        storage_provider=provider,
    )

    output_file = bronze_root / "branches" / "batch_id=batch_test_provider" / "branches.parquet"

    bronze_dataframe = provider.read_parquet(output_file)

    assert result["batch_id"] == "batch_test_provider"
    assert result["row_count"] == len(source_dataframe)
    assert provider.exists(output_file)

    pd.testing.assert_frame_equal(
        bronze_dataframe[source_dataframe.columns],
        source_dataframe,
    )
