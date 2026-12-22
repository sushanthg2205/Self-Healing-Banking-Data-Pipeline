"""Provider-independent Bronze ingestion for the banking lakehouse."""

import logging
import uuid
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

from config.lakehouse_config import (
    BANKING_DATASETS,
    BANKING_RAW_DIR,
    LAKEHOUSE_COMPRESSION,
    LAKEHOUSE_LAYERS,
)
from config.logging_config import configure_logging
from src.storage.factory import create_storage_provider
from src.storage.providers import StorageProvider

logger = logging.getLogger(__name__)


def create_batch_id() -> str:
    """Create a unique ID for one Bronze ingestion run."""
    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    return f"batch_{timestamp}_{uuid.uuid4().hex[:8]}"


def _join_storage_path(
    root: Path | str,
    *parts: str,
) -> Path | str:
    """Join a local filesystem path or an object-storage prefix."""
    if isinstance(root, Path):
        return root.joinpath(*parts)

    normalized_root = str(root).rstrip("/")
    normalized_parts = [str(part).strip("/") for part in parts]

    return "/".join([normalized_root, *normalized_parts])


def _filename(path: Path | str) -> str:
    """Return the final filename from a local path or object key."""
    if isinstance(path, Path):
        return path.name

    return PurePosixPath(str(path).replace("\\", "/")).name


def ingest_dataset(
    dataset_name: str,
    batch_id: str,
    raw_root: Path | str | None = None,
    bronze_root: Path | str | None = None,
    storage_provider: StorageProvider | None = None,
) -> dict:
    """
    Ingest one raw Parquet dataset into a separate Bronze batch location.

    Local filesystem paths remain supported. When using S3, raw_root and
    bronze_root must be bucket-relative object prefixes.
    """
    if dataset_name not in BANKING_DATASETS:
        raise ValueError(f"Unknown banking dataset: {dataset_name}")

    if not batch_id or not batch_id.strip():
        raise ValueError("Batch ID must not be empty.")

    provider = storage_provider or create_storage_provider()

    source_root = raw_root if raw_root is not None else BANKING_RAW_DIR
    target_root = bronze_root if bronze_root is not None else LAKEHOUSE_LAYERS["bronze"]

    source_file = _join_storage_path(
        source_root,
        dataset_name,
        f"{dataset_name}.parquet",
    )

    if not provider.exists(source_file):
        raise FileNotFoundError(f"Raw dataset not found: {source_file}")

    dataframe = provider.read_parquet(source_file)

    if dataframe.empty:
        raise ValueError(f"Raw dataset is empty: {dataset_name}")

    if "ingestion_batch_id" in dataframe.columns:
        raise ValueError(f"Raw dataset already contains ingestion metadata: {dataset_name}")

    ingested_at = datetime.now(UTC).isoformat()

    bronze_dataframe = dataframe.copy()
    bronze_dataframe["ingestion_batch_id"] = batch_id
    bronze_dataframe["ingested_at"] = ingested_at
    bronze_dataframe["source_file"] = _filename(source_file)
    bronze_dataframe["source_layer"] = "raw"

    batch_directory = _join_storage_path(
        target_root,
        dataset_name,
        f"batch_id={batch_id}",
    )

    output_file = _join_storage_path(
        batch_directory,
        f"{dataset_name}.parquet",
    )

    provider.write_parquet(
        bronze_dataframe,
        output_file,
        compression=LAKEHOUSE_COMPRESSION,
    )

    manifest = {
        "dataset_name": dataset_name,
        "batch_id": batch_id,
        "source_layer": "raw",
        "source_file": str(source_file),
        "output_file": str(output_file),
        "row_count": len(bronze_dataframe),
        "column_count": len(bronze_dataframe.columns),
        "ingested_at": ingested_at,
        "format": "parquet",
        "compression": LAKEHOUSE_COMPRESSION,
    }

    manifest_file = _join_storage_path(batch_directory, "manifest.json")
    provider.write_json(manifest, manifest_file)

    logger.info(
        "Bronze ingestion completed: dataset=%s rows=%s batch=%s",
        dataset_name,
        len(bronze_dataframe),
        batch_id,
    )

    return manifest


def run_bronze_ingestion(
    batch_id: str | None = None,
    storage_provider: StorageProvider | None = None,
    raw_root: Path | str | None = None,
    bronze_root: Path | str | None = None,
) -> list[dict]:
    """Ingest all configured banking datasets using one shared batch ID."""
    configure_logging()

    provider = storage_provider or create_storage_provider()
    current_batch_id = batch_id or create_batch_id()
    results = []

    logger.info("Starting Bronze ingestion: batch=%s", current_batch_id)

    for dataset_name in BANKING_DATASETS:
        result = ingest_dataset(
            dataset_name=dataset_name,
            batch_id=current_batch_id,
            raw_root=raw_root,
            bronze_root=bronze_root,
            storage_provider=provider,
        )
        results.append(result)

    total_rows = sum(result["row_count"] for result in results)

    logger.info(
        "Bronze ingestion finished: datasets=%s total_rows=%s batch=%s",
        len(results),
        total_rows,
        current_batch_id,
    )

    print("\nBRONZE INGESTION SUMMARY")
    print("=" * 72)
    print(f"Batch ID: {current_batch_id}")
    print(f"Datasets ingested: {len(results)}")
    print(f"Total rows ingested: {total_rows:,}")
    print("-" * 72)

    for result in results:
        print(
            f"{result['dataset_name']:<15} "
            f"{result['row_count']:>12,} rows  "
            f"{result['column_count']:>3} columns"
        )

    print("=" * 72)
    print("BRONZE INGESTION SUCCESSFUL")

    return results


if __name__ == "__main__":
    run_bronze_ingestion()
