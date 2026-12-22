"""Register Bronze, Silver, and Gold tables in local or AWS Glue catalogs."""

import logging
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa

from config.lakehouse_config import BANKING_DATASETS, LAKEHOUSE_LAYERS
from config.settings import Settings, get_settings
from src.lakehouse.gold.analytics import find_latest_silver_batch
from src.storage.catalog import CatalogProvider, create_catalog_provider
from src.storage.factory import create_storage_provider
from src.storage.providers import StorageProvider

logger = logging.getLogger(__name__)

GOLD_TABLES = [
    "banking_kpis",
    "customer_analytics",
    "transaction_analytics",
    "loan_analytics",
    "branch_analytics",
    "daily_transaction_summary",
]

LAYERS = ("bronze", "silver", "gold")


def _join_path(root: Path | str, *parts: str) -> Path | str:
    """Join local filesystem paths or bucket-relative object keys."""
    if isinstance(root, Path):
        return root.joinpath(*parts)

    normalized_root = str(root).replace("\\", "/").strip("/")
    normalized_parts = [str(part).replace("\\", "/").strip("/") for part in parts]

    return "/".join([normalized_root, *normalized_parts])


def _arrow_type_to_glue(data_type: pa.DataType) -> str:
    """Convert a PyArrow type into an AWS Glue/Hive-compatible type."""
    if pa.types.is_string(data_type) or pa.types.is_large_string(data_type):
        return "string"
    if pa.types.is_boolean(data_type):
        return "boolean"
    if pa.types.is_int8(data_type) or pa.types.is_int16(data_type):
        return "smallint"
    if pa.types.is_int32(data_type):
        return "int"
    if pa.types.is_int64(data_type):
        return "bigint"
    if pa.types.is_float16(data_type) or pa.types.is_float32(data_type):
        return "float"
    if pa.types.is_float64(data_type):
        return "double"
    if pa.types.is_decimal(data_type):
        return f"decimal({data_type.precision},{data_type.scale})"
    if pa.types.is_timestamp(data_type):
        return "timestamp"
    if pa.types.is_date(data_type):
        return "date"
    if pa.types.is_binary(data_type) or pa.types.is_large_binary(data_type):
        return "binary"

    raise TypeError(f"Unsupported Parquet column type for catalog registration: {data_type}")


def _get_columns(dataframe: pd.DataFrame) -> list[dict[str, str]]:
    """Derive Glue column definitions from data read by the storage provider."""
    if not isinstance(dataframe, pd.DataFrame):
        raise TypeError("Expected a pandas DataFrame for schema extraction.")

    schema = pa.Table.from_pandas(
        dataframe,
        preserve_index=False,
    ).schema

    columns = [
        {
            "Name": field.name,
            "Type": _arrow_type_to_glue(field.type),
        }
        for field in schema
    ]

    if not columns:
        raise ValueError("The Parquet dataset has no columns.")

    return columns


def _layer_table_names() -> dict[str, list[str]]:
    """Return the physical table names for every lakehouse layer."""
    return {
        "bronze": [f"bronze_{name}" for name in BANKING_DATASETS],
        "silver": [f"silver_{name}" for name in BANKING_DATASETS],
        "gold": [f"gold_{name}" for name in GOLD_TABLES],
    }


def _source_names() -> dict[str, list[str]]:
    """Return corresponding dataset or analytics names."""
    return {
        "bronze": list(BANKING_DATASETS),
        "silver": list(BANKING_DATASETS),
        "gold": GOLD_TABLES.copy(),
    }


def _aws_layer_roots(settings: Settings) -> dict[str, str]:
    """Build bucket-relative layer prefixes for the configured S3 lakehouse."""
    if not isinstance(settings.s3_bucket_name, str) or not settings.s3_bucket_name.strip():
        raise ValueError("S3_BUCKET_NAME must be configured when APP_ENV is 'aws'.")

    prefix_value = settings.s3_lakehouse_prefix

    if not isinstance(prefix_value, str):
        raise ValueError("S3_LAKEHOUSE_PREFIX must be a string.")

    prefix = prefix_value.replace("\\", "/").strip("/")

    if not prefix.strip():
        raise ValueError("S3_LAKEHOUSE_PREFIX must not be empty.")

    if "://" in prefix or prefix.lower().startswith("s3:"):
        raise ValueError("S3_LAKEHOUSE_PREFIX must be bucket-relative.")

    if any(part in {".", ".."} for part in prefix.split("/")):
        raise ValueError("S3_LAKEHOUSE_PREFIX must not contain traversal segments.")

    return {layer: f"{prefix}/{layer}/banking" for layer in LAYERS}


def _s3_table_location(bucket_name: str, dataset_directory: str | Path) -> str:
    """Convert a validated bucket-relative object prefix into a Glue S3 table location."""
    if not isinstance(bucket_name, str) or not bucket_name.strip():
        raise ValueError("An S3 bucket name is required.")

    if bucket_name != bucket_name.strip():
        raise ValueError("S3 bucket names must not contain surrounding whitespace.")

    if (
        "://" in bucket_name
        or bucket_name.lower().startswith("s3:")
        or "/" in bucket_name
        or "\\" in bucket_name
        or any(character.isspace() for character in bucket_name)
    ):
        raise ValueError("Invalid S3 bucket name.")

    key_value = str(dataset_directory).replace("\\", "/").strip("/")

    if not key_value.strip():
        raise ValueError("AWS table paths must be non-empty bucket-relative prefixes.")

    if "://" in key_value or key_value.lower().startswith("s3:"):
        raise ValueError("AWS table paths must be bucket-relative prefixes, not full URIs.")

    if any(part in {".", ".."} for part in key_value.split("/")):
        raise ValueError("AWS table paths must not contain traversal segments.")

    return f"s3://{bucket_name}/{key_value}/"


def register_lakehouse_catalog(
    batch_id: str | None = None,
    storage_provider: StorageProvider | None = None,
    catalog_provider: CatalogProvider | None = None,
    layer_roots: dict[str, Path | str] | None = None,
    database_name: str | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """
    Register all 18 lakehouse tables and their batch partitions.

    Local mode uses filesystem paths and the JSON catalog.
    AWS mode uses bucket-relative S3 object keys and full S3 URIs
    for Glue table locations.

    AWS registration assumes the expected Parquet files and manifests
    have already been written to the configured S3 prefixes.
    """
    current_settings = settings or get_settings()

    if current_settings.app_env not in {"local", "aws"}:
        raise ValueError(f"Unsupported application environment: {current_settings.app_env}")

    provider = storage_provider or create_storage_provider(settings=current_settings)
    catalog = catalog_provider or create_catalog_provider(settings=current_settings)

    if layer_roots is not None:
        roots = layer_roots
    elif current_settings.app_env == "aws":
        roots = _aws_layer_roots(current_settings)
    else:
        roots = LAKEHOUSE_LAYERS

    missing_layers = set(LAYERS) - set(roots)

    if missing_layers:
        raise ValueError(f"Missing lakehouse layer roots: {sorted(missing_layers)}")

    if batch_id is not None and (not isinstance(batch_id, str) or not batch_id.strip()):
        raise ValueError("A valid batch ID is required.")

    current_batch = batch_id or find_latest_silver_batch(
        silver_root=roots["silver"],
        storage_provider=provider,
    )

    if not current_batch or not current_batch.strip():
        raise ValueError("A valid batch ID is required.")

    current_database = database_name or current_settings.glue_database_name

    table_names = _layer_table_names()
    source_names = _source_names()

    registrations = []
    failures = []

    for layer in LAYERS:
        for source_name, table_name in zip(
            source_names[layer],
            table_names[layer],
            strict=True,
        ):
            dataset_directory = _join_path(
                roots[layer],
                source_name,
            )

            batch_directory = _join_path(
                dataset_directory,
                f"batch_id={current_batch}",
            )

            parquet_file = _join_path(
                batch_directory,
                f"{source_name}.parquet",
            )

            manifest_file = _join_path(
                batch_directory,
                "manifest.json",
            )

            try:
                if not provider.exists(parquet_file):
                    raise FileNotFoundError(f"Parquet file not found: {parquet_file}")

                if not provider.exists(manifest_file):
                    raise FileNotFoundError(f"Manifest not found: {manifest_file}")

                manifest = provider.read_json(manifest_file)

                if manifest.get("batch_id") != current_batch:
                    raise ValueError(
                        f"Manifest batch mismatch for {table_name}: {manifest.get('batch_id')!r}"
                    )

                dataframe = provider.read_parquet(parquet_file)

                if dataframe.empty:
                    raise ValueError(f"Cannot register an empty dataset: {table_name}")

                columns = _get_columns(dataframe)

                if current_settings.app_env == "aws":
                    location = _s3_table_location(
                        current_settings.s3_bucket_name or "",
                        dataset_directory,
                    )
                else:
                    location = str(dataset_directory)

                catalog.register_table(
                    table_name=table_name,
                    location=location,
                    columns=columns,
                    database_name=current_database,
                    partition_keys=[
                        {
                            "Name": "batch_id",
                            "Type": "string",
                        }
                    ],
                    partition_values=[current_batch],
                    description=(
                        f"{layer.title()} banking lakehouse table for the {source_name} dataset."
                    ),
                )

                registrations.append(
                    {
                        "layer": layer,
                        "table_name": table_name,
                        "batch_id": current_batch,
                        "row_count": len(dataframe),
                        "column_count": len(columns),
                        "location": location,
                        "status": "REGISTERED",
                    }
                )

                logger.info(
                    "Catalog table registered: database=%s table=%s batch=%s location=%s",
                    current_database,
                    table_name,
                    current_batch,
                    location,
                )

            except Exception as error:
                failures.append(
                    {
                        "layer": layer,
                        "table_name": table_name,
                        "error": str(error),
                    }
                )

                logger.exception(
                    "Catalog registration failed for %s",
                    table_name,
                )

    report = {
        "database_name": current_database,
        "batch_id": current_batch,
        "expected_tables": 18,
        "registered_tables": len(registrations),
        "failed_tables": len(failures),
        "status": ("SUCCESS" if not failures and len(registrations) == 18 else "FAILED"),
        "registrations": registrations,
        "failures": failures,
    }

    if failures:
        logger.error(
            "Catalog registration completed with errors: registered=%s failed=%s",
            len(registrations),
            len(failures),
        )
    else:
        logger.info("All 18 lakehouse tables registered successfully.")

    return report
