"""Provider-independent Silver transformation for the banking lakehouse."""

import logging
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

import pandas as pd

from config.lakehouse_config import (
    BANKING_DATASETS,
    LAKEHOUSE_COMPRESSION,
    LAKEHOUSE_LAYERS,
)
from config.logging_config import configure_logging
from src.storage.factory import create_storage_provider
from src.storage.providers import StorageProvider

logger = logging.getLogger(__name__)

DATASET_ORDER = [
    "branches",
    "customers",
    "accounts",
    "transactions",
    "loans",
    "payments",
]

REQUIRED_COLUMNS = {
    "branches": [
        "branch_id",
        "branch_name",
        "city",
        "state",
        "ifsc_code",
    ],
    "customers": [
        "customer_id",
        "first_name",
        "last_name",
        "email",
        "phone",
        "date_of_birth",
        "branch_id",
    ],
    "accounts": [
        "account_id",
        "account_number",
        "customer_id",
        "branch_id",
        "account_type",
        "balance",
        "currency",
        "account_status",
        "opened_at",
    ],
    "transactions": [
        "transaction_id",
        "account_id",
        "transaction_type",
        "amount",
        "currency",
        "transaction_status",
        "transaction_timestamp",
        "channel",
    ],
    "loans": [
        "loan_id",
        "customer_id",
        "account_id",
        "loan_type",
        "principal_amount",
        "interest_rate",
        "loan_term_months",
        "outstanding_amount",
        "loan_status",
    ],
    "payments": [
        "payment_id",
        "transaction_id",
        "payment_amount",
        "payment_status",
        "payment_method",
        "payment_timestamp",
    ],
}

FOREIGN_KEYS = {
    "customers": {"branch_id": "branches"},
    "accounts": {
        "customer_id": "customers",
        "branch_id": "branches",
    },
    "transactions": {"account_id": "accounts"},
    "loans": {
        "customer_id": "customers",
        "account_id": "accounts",
    },
    "payments": {"transaction_id": "transactions"},
}

UPPERCASE_COLUMNS = {
    "account_type",
    "currency",
    "account_status",
    "transaction_type",
    "transaction_status",
    "channel",
    "loan_type",
    "loan_status",
    "payment_status",
    "payment_method",
}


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


def normalize_dataframe(dataframe: pd.DataFrame) -> pd.DataFrame:
    """Trim text fields and standardize selected categorical values."""
    result = dataframe.copy()

    for column in result.select_dtypes(include=["object"]).columns:
        result[column] = result[column].map(
            lambda value: value.strip() if isinstance(value, str) else value
        )

    if "email" in result.columns:
        result["email"] = result["email"].str.lower()

    for column in UPPERCASE_COLUMNS.intersection(result.columns):
        result[column] = result[column].str.upper()

    return result


def validate_dataset(
    dataset_name: str,
    dataframe: pd.DataFrame,
    parent_keys: dict[str, set[str]],
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """
    Separate valid and invalid records.

    Invalid rows receive one or more explicit quarantine reasons.
    """
    if dataset_name not in BANKING_DATASETS:
        raise ValueError(f"Unknown banking dataset: {dataset_name}")

    cleaned = normalize_dataframe(dataframe)
    reasons = pd.Series("", index=cleaned.index, dtype="object")

    def add_reason(mask: pd.Series, reason: str) -> None:
        nonlocal reasons
        mask = mask.fillna(False)
        reasons.loc[mask] = reasons.loc[mask].map(
            lambda current: f"{current}; {reason}" if current else reason
        )

    for column in REQUIRED_COLUMNS[dataset_name]:
        if column not in cleaned.columns:
            raise ValueError(f"Required column '{column}' missing from {dataset_name}")
        add_reason(
            cleaned[column].isna() | cleaned[column].astype("string").str.strip().eq(""),
            f"missing_required:{column}",
        )

    primary_key = BANKING_DATASETS[dataset_name]["primary_key"]
    duplicate_mask = cleaned[primary_key].duplicated(keep=False)
    add_reason(duplicate_mask, f"duplicate_primary_key:{primary_key}")

    for child_column, parent_dataset in FOREIGN_KEYS.get(dataset_name, {}).items():
        valid_parent_keys = parent_keys.get(parent_dataset, set())
        invalid_fk = cleaned[child_column].notna() & ~cleaned[child_column].isin(valid_parent_keys)
        add_reason(
            invalid_fk,
            f"invalid_foreign_key:{child_column}->{parent_dataset}",
        )

    positive_columns = {
        "transactions": ["amount"],
        "loans": ["principal_amount"],
        "payments": ["payment_amount"],
    }.get(dataset_name, [])

    for column in positive_columns:
        values = pd.to_numeric(cleaned[column], errors="coerce")
        add_reason(
            values.isna() | values.le(0),
            f"invalid_positive_amount:{column}",
        )

    if dataset_name == "accounts":
        balance = pd.to_numeric(cleaned["balance"], errors="coerce")
        add_reason(
            balance.isna() | balance.lt(0),
            "invalid_non_negative_amount:balance",
        )

    if dataset_name == "loans":
        outstanding = pd.to_numeric(cleaned["outstanding_amount"], errors="coerce")
        principal = pd.to_numeric(cleaned["principal_amount"], errors="coerce")
        interest = pd.to_numeric(cleaned["interest_rate"], errors="coerce")
        term = pd.to_numeric(cleaned["loan_term_months"], errors="coerce")

        add_reason(
            outstanding.isna() | outstanding.lt(0),
            "invalid_non_negative_amount:outstanding_amount",
        )
        add_reason(
            outstanding.gt(principal),
            "outstanding_exceeds_principal",
        )
        add_reason(
            interest.isna() | interest.lt(0) | interest.gt(100),
            "invalid_interest_rate",
        )
        add_reason(
            term.isna() | term.le(0),
            "invalid_loan_term",
        )

    rejected_mask = reasons.ne("")
    valid_dataframe = cleaned.loc[~rejected_mask].copy()
    quarantine_dataframe = cleaned.loc[rejected_mask].copy()

    if not quarantine_dataframe.empty:
        quarantine_dataframe["quarantine_reason"] = reasons.loc[rejected_mask]
        quarantine_dataframe["quarantined_at"] = datetime.now(UTC).isoformat()

    return valid_dataframe, quarantine_dataframe


def find_common_batch_id(
    bronze_root: Path | str,
    storage_provider: StorageProvider | None = None,
) -> str:
    """Find the latest batch ID shared by all six Bronze datasets."""
    provider = storage_provider or create_storage_provider()
    batch_sets = []

    for dataset_name in DATASET_ORDER:
        dataset_prefix = _join_storage_path(bronze_root, dataset_name)
        directory_names = provider.list_directories(dataset_prefix)

        batches = {
            name.removeprefix("batch_id=")
            for name in directory_names
            if name.startswith("batch_id=") and name.removeprefix("batch_id=")
        }

        if not batches:
            raise FileNotFoundError(f"No Bronze batches found for {dataset_name}: {dataset_prefix}")

        batch_sets.append(batches)

    common_batches = set.intersection(*batch_sets)

    if not common_batches:
        raise ValueError("No common Bronze batch exists across all datasets")

    return sorted(common_batches)[-1]


def transform_dataset(
    dataset_name: str,
    batch_id: str,
    parent_keys: dict[str, set[str]],
    bronze_root: Path | str | None = None,
    silver_root: Path | str | None = None,
    quarantine_root: Path | str | None = None,
    storage_provider: StorageProvider | None = None,
) -> dict:
    """Transform one Bronze dataset and persist Silver and Quarantine files."""
    if dataset_name not in BANKING_DATASETS:
        raise ValueError(f"Unknown banking dataset: {dataset_name}")

    if not batch_id or not batch_id.strip():
        raise ValueError("Batch ID must not be empty.")

    provider = storage_provider or create_storage_provider()

    bronze_base = bronze_root if bronze_root is not None else LAKEHOUSE_LAYERS["bronze"]
    silver_base = silver_root if silver_root is not None else LAKEHOUSE_LAYERS["silver"]
    quarantine_base = (
        quarantine_root if quarantine_root is not None else LAKEHOUSE_LAYERS["quarantine"]
    )

    source_file = _join_storage_path(
        bronze_base,
        dataset_name,
        f"batch_id={batch_id}",
        f"{dataset_name}.parquet",
    )

    if not provider.exists(source_file):
        raise FileNotFoundError(f"Bronze dataset not found: {source_file}")

    bronze_dataframe = provider.read_parquet(source_file)

    valid_dataframe, rejected_dataframe = validate_dataset(
        dataset_name,
        bronze_dataframe,
        parent_keys,
    )

    silver_directory = _join_storage_path(
        silver_base,
        dataset_name,
        f"batch_id={batch_id}",
    )
    quarantine_directory = _join_storage_path(
        quarantine_base,
        dataset_name,
        f"batch_id={batch_id}",
    )

    silver_file = _join_storage_path(
        silver_directory,
        f"{dataset_name}.parquet",
    )
    quarantine_file = _join_storage_path(
        quarantine_directory,
        f"{dataset_name}.parquet",
    )
    manifest_file = _join_storage_path(silver_directory, "manifest.json")

    provider.write_parquet(
        valid_dataframe,
        silver_file,
        compression=LAKEHOUSE_COMPRESSION,
    )

    if not rejected_dataframe.empty:
        provider.write_parquet(
            rejected_dataframe,
            quarantine_file,
            compression=LAKEHOUSE_COMPRESSION,
        )

    manifest = {
        "dataset_name": dataset_name,
        "batch_id": batch_id,
        "bronze_rows": len(bronze_dataframe),
        "silver_rows": len(valid_dataframe),
        "quarantine_rows": len(rejected_dataframe),
        "silver_file": str(silver_file),
        "quarantine_file": (str(quarantine_file) if not rejected_dataframe.empty else None),
        "processed_at": datetime.now(UTC).isoformat(),
    }

    provider.write_json(manifest, manifest_file)

    logger.info(
        "Silver transformation: dataset=%s silver=%s quarantine=%s",
        dataset_name,
        len(valid_dataframe),
        len(rejected_dataframe),
    )

    return manifest


def run_silver_transformation(
    batch_id: str | None = None,
    storage_provider: StorageProvider | None = None,
    bronze_root: Path | str | None = None,
    silver_root: Path | str | None = None,
    quarantine_root: Path | str | None = None,
) -> list[dict]:
    """Transform all six datasets in foreign-key dependency order."""
    configure_logging()

    provider = storage_provider or create_storage_provider()

    current_bronze_root = bronze_root if bronze_root is not None else LAKEHOUSE_LAYERS["bronze"]
    current_silver_root = silver_root if silver_root is not None else LAKEHOUSE_LAYERS["silver"]
    current_quarantine_root = (
        quarantine_root if quarantine_root is not None else LAKEHOUSE_LAYERS["quarantine"]
    )

    current_batch_id = batch_id or find_common_batch_id(
        current_bronze_root,
        storage_provider=provider,
    )

    logger.info("Starting Silver transformation: batch=%s", current_batch_id)

    parent_keys: dict[str, set[str]] = {}
    results = []

    for dataset_name in DATASET_ORDER:
        result = transform_dataset(
            dataset_name=dataset_name,
            batch_id=current_batch_id,
            parent_keys=parent_keys,
            bronze_root=current_bronze_root,
            silver_root=current_silver_root,
            quarantine_root=current_quarantine_root,
            storage_provider=provider,
        )
        results.append(result)

        primary_key = BANKING_DATASETS[dataset_name]["primary_key"]
        silver_file = _join_storage_path(
            current_silver_root,
            dataset_name,
            f"batch_id={current_batch_id}",
            f"{dataset_name}.parquet",
        )
        silver_dataframe = provider.read_parquet(silver_file)

        parent_keys[dataset_name] = set(silver_dataframe[primary_key].dropna().astype(str))

    total_bronze = sum(item["bronze_rows"] for item in results)
    total_silver = sum(item["silver_rows"] for item in results)
    total_quarantine = sum(item["quarantine_rows"] for item in results)

    print("\nSILVER TRANSFORMATION SUMMARY")
    print("=" * 78)
    print(f"Batch ID: {current_batch_id}")
    print(f"Datasets processed: {len(results)}")
    print(f"Bronze records: {total_bronze:,}")
    print(f"Silver records: {total_silver:,}")
    print(f"Quarantined records: {total_quarantine:,}")
    print("-" * 78)

    for item in results:
        print(
            f"{item['dataset_name']:<15}"
            f" Bronze={item['bronze_rows']:>10,}"
            f" Silver={item['silver_rows']:>10,}"
            f" Quarantine={item['quarantine_rows']:>8,}"
        )

    print("=" * 78)
    print("SILVER TRANSFORMATION COMPLETED")

    return results


if __name__ == "__main__":
    run_silver_transformation()
