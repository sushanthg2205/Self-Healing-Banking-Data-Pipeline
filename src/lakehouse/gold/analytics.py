import logging
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from config.lakehouse_config import (
    LAKEHOUSE_COMPRESSION,
    LAKEHOUSE_LAYERS,
)
from config.logging_config import configure_logging
from src.storage.factory import create_storage_provider
from src.storage.providers import StorageProvider

logger = logging.getLogger(__name__)

DATASET_NAMES = [
    "branches",
    "customers",
    "accounts",
    "transactions",
    "loans",
    "payments",
]


def _join_storage_path(root: Path | str, *parts: str) -> Path | str:
    """Join path components for either local storage or an object-store prefix."""
    if isinstance(root, Path):
        return root.joinpath(*parts)

    return "/".join([str(root).strip("/"), *[part.strip("/") for part in parts]])


def load_silver_datasets(
    batch_id: str,
    silver_root: Path | str | None = None,
    storage_provider: StorageProvider | None = None,
) -> dict[str, pd.DataFrame]:
    """Load all six Silver datasets for one batch through a storage provider."""
    provider = storage_provider or create_storage_provider()
    root = silver_root or LAKEHOUSE_LAYERS["silver"]
    datasets = {}

    for name in DATASET_NAMES:
        file_path = _join_storage_path(
            root,
            name,
            f"batch_id={batch_id}",
            f"{name}.parquet",
        )

        if not provider.exists(file_path):
            raise FileNotFoundError(f"Silver dataset not found: {file_path}")

        datasets[name] = provider.read_parquet(file_path)

    return datasets


def build_gold_tables(
    datasets: dict[str, pd.DataFrame],
) -> dict[str, pd.DataFrame]:
    """Build business analytics tables from the six Silver datasets."""
    missing = set(DATASET_NAMES) - set(datasets)
    if missing:
        raise ValueError(f"Missing Silver datasets: {sorted(missing)}")

    branches = datasets["branches"].copy()
    customers = datasets["customers"].copy()
    accounts = datasets["accounts"].copy()
    transactions = datasets["transactions"].copy()
    loans = datasets["loans"].copy()
    payments = datasets["payments"].copy()

    transactions["amount"] = pd.to_numeric(transactions["amount"], errors="coerce")

    accounts["balance"] = pd.to_numeric(accounts["balance"], errors="coerce")
    loans["principal_amount"] = pd.to_numeric(loans["principal_amount"], errors="coerce")
    loans["outstanding_amount"] = pd.to_numeric(loans["outstanding_amount"], errors="coerce")

    transactions["transaction_timestamp"] = pd.to_datetime(
        transactions["transaction_timestamp"], errors="coerce"
    )

    account_metrics = (
        accounts.groupby("customer_id")
        .agg(
            account_count=("account_id", "nunique"),
            total_account_balance=("balance", "sum"),
            average_account_balance=("balance", "mean"),
        )
        .reset_index()
    )

    account_customer = accounts[["account_id", "customer_id"]]
    transaction_details = transactions.merge(
        account_customer,
        on="account_id",
        how="left",
        validate="many_to_one",
    )

    transaction_metrics = (
        transaction_details.groupby("customer_id")
        .agg(
            transaction_count=("transaction_id", "nunique"),
            total_transaction_amount=("amount", "sum"),
        )
        .reset_index()
    )

    successful_transactions = transaction_details[
        transaction_details["transaction_status"].eq("SUCCESS")
    ]
    successful_metrics = (
        successful_transactions.groupby("customer_id")
        .agg(
            successful_transaction_count=("transaction_id", "nunique"),
            successful_transaction_amount=("amount", "sum"),
        )
        .reset_index()
    )

    loan_metrics = (
        loans.groupby("customer_id")
        .agg(
            loan_count=("loan_id", "nunique"),
            total_loan_principal=("principal_amount", "sum"),
            total_loan_outstanding=("outstanding_amount", "sum"),
        )
        .reset_index()
    )

    customer_analytics = (
        customers.merge(account_metrics, on="customer_id", how="left")
        .merge(transaction_metrics, on="customer_id", how="left")
        .merge(successful_metrics, on="customer_id", how="left")
        .merge(loan_metrics, on="customer_id", how="left")
    )

    customer_metric_columns = [
        "account_count",
        "total_account_balance",
        "average_account_balance",
        "transaction_count",
        "total_transaction_amount",
        "successful_transaction_count",
        "successful_transaction_amount",
        "loan_count",
        "total_loan_principal",
        "total_loan_outstanding",
    ]
    customer_analytics[customer_metric_columns] = customer_analytics[
        customer_metric_columns
    ].fillna(0)

    transaction_analytics = (
        transactions.groupby(
            ["transaction_type", "transaction_status", "channel"],
            dropna=False,
        )
        .agg(
            transaction_count=("transaction_id", "nunique"),
            total_amount=("amount", "sum"),
            average_amount=("amount", "mean"),
        )
        .reset_index()
    )

    loan_analytics = (
        loans.groupby(
            ["loan_type", "loan_status"],
            dropna=False,
        )
        .agg(
            loan_count=("loan_id", "nunique"),
            total_principal=("principal_amount", "sum"),
            total_outstanding=("outstanding_amount", "sum"),
            average_interest_rate=("interest_rate", "mean"),
            average_loan_term_months=("loan_term_months", "mean"),
        )
        .reset_index()
    )

    daily_source = transactions.dropna(subset=["transaction_timestamp"]).copy()
    daily_source["transaction_date"] = daily_source["transaction_timestamp"].dt.date

    daily_transaction_summary = (
        daily_source.groupby("transaction_date")
        .agg(
            transaction_count=("transaction_id", "nunique"),
            total_transaction_amount=("amount", "sum"),
            successful_transaction_count=(
                "transaction_status",
                lambda values: values.eq("SUCCESS").sum(),
            ),
            failed_transaction_count=(
                "transaction_status",
                lambda values: values.eq("FAILED").sum(),
            ),
        )
        .reset_index()
    )

    branch_customer_metrics = (
        customers.groupby("branch_id").agg(customer_count=("customer_id", "nunique")).reset_index()
    )

    branch_account_metrics = (
        accounts.groupby("branch_id")
        .agg(
            account_count=("account_id", "nunique"),
            total_account_balance=("balance", "sum"),
        )
        .reset_index()
    )

    branch_transaction_details = transactions.merge(
        account_customer.merge(
            accounts[["account_id", "branch_id"]],
            on="account_id",
            how="inner",
            validate="one_to_one",
        )[["account_id", "branch_id"]],
        on="account_id",
        how="left",
        validate="many_to_one",
    )

    branch_transaction_metrics = (
        branch_transaction_details.groupby("branch_id")
        .agg(
            transaction_count=("transaction_id", "nunique"),
            total_transaction_amount=("amount", "sum"),
        )
        .reset_index()
    )

    branch_analytics = (
        branches.merge(branch_customer_metrics, on="branch_id", how="left")
        .merge(branch_account_metrics, on="branch_id", how="left")
        .merge(branch_transaction_metrics, on="branch_id", how="left")
    )

    branch_metric_columns = [
        "customer_count",
        "account_count",
        "total_account_balance",
        "transaction_count",
        "total_transaction_amount",
    ]
    branch_analytics[branch_metric_columns] = branch_analytics[branch_metric_columns].fillna(0)

    successful = transactions[transactions["transaction_status"].eq("SUCCESS")]
    failed = transactions[transactions["transaction_status"].eq("FAILED")]

    banking_kpis = pd.DataFrame(
        [
            {
                "total_branches": branches["branch_id"].nunique(),
                "total_customers": customers["customer_id"].nunique(),
                "total_accounts": accounts["account_id"].nunique(),
                "total_transactions": transactions["transaction_id"].nunique(),
                "successful_transactions": successful["transaction_id"].nunique(),
                "failed_transactions": failed["transaction_id"].nunique(),
                "total_transaction_amount": transactions["amount"].sum(),
                "successful_transaction_amount": successful["amount"].sum(),
                "total_account_balance": accounts["balance"].sum(),
                "total_loans": loans["loan_id"].nunique(),
                "total_loan_principal": loans["principal_amount"].sum(),
                "total_loan_outstanding": loans["outstanding_amount"].sum(),
                "total_payments": payments["payment_id"].nunique(),
                "total_payment_amount": payments["payment_amount"].sum(),
                "successful_payment_count": payments["payment_status"].eq("SUCCESS").sum(),
                "failed_payment_count": payments["payment_status"].eq("FAILED").sum(),
            }
        ]
    )

    return {
        "banking_kpis": banking_kpis,
        "customer_analytics": customer_analytics,
        "transaction_analytics": transaction_analytics,
        "loan_analytics": loan_analytics,
        "branch_analytics": branch_analytics,
        "daily_transaction_summary": daily_transaction_summary,
    }


def write_gold_tables(
    tables: dict[str, pd.DataFrame],
    batch_id: str,
    gold_root: Path | str | None = None,
    storage_provider: StorageProvider | None = None,
) -> list[dict]:
    """Write Gold Parquet tables and manifests through a storage provider."""
    provider = storage_provider or create_storage_provider()
    root = gold_root or LAKEHOUSE_LAYERS["gold"]
    results = []

    for table_name, dataframe in tables.items():
        table_directory = _join_storage_path(
            root,
            table_name,
            f"batch_id={batch_id}",
        )

        output_file = _join_storage_path(
            table_directory,
            f"{table_name}.parquet",
        )
        manifest_file = _join_storage_path(
            table_directory,
            "manifest.json",
        )

        provider.write_parquet(
            dataframe,
            output_file,
            compression=LAKEHOUSE_COMPRESSION,
        )

        manifest = {
            "table_name": table_name,
            "batch_id": batch_id,
            "row_count": len(dataframe),
            "column_count": len(dataframe.columns),
            "output_file": str(output_file),
            "created_at": datetime.now(UTC).isoformat(),
            "format": "parquet",
            "compression": LAKEHOUSE_COMPRESSION,
        }

        provider.write_json(manifest, manifest_file)
        results.append(manifest)

        logger.info(
            "Gold table written: table=%s rows=%s",
            table_name,
            len(dataframe),
        )

    return results


def find_latest_silver_batch(
    silver_root: Path | str | None = None,
    storage_provider: StorageProvider | None = None,
) -> str:
    """Find the latest batch shared by all six Silver datasets."""
    provider = storage_provider or create_storage_provider()
    root = silver_root or LAKEHOUSE_LAYERS["silver"]
    batch_sets = []

    for name in DATASET_NAMES:
        dataset_prefix = _join_storage_path(root, name)
        directory_names = provider.list_directories(dataset_prefix)

        batches = {
            directory.removeprefix("batch_id=")
            for directory in directory_names
            if directory.startswith("batch_id=")
        }

        if not batches:
            raise FileNotFoundError(f"No Silver batch found for {name}")

        batch_sets.append(batches)

    common = set.intersection(*batch_sets)
    if not common:
        raise ValueError("No common Silver batch found")

    return sorted(common)[-1]


def run_gold_analytics(
    batch_id: str | None = None,
    storage_provider: StorageProvider | None = None,
    silver_root: Path | str | None = None,
    gold_root: Path | str | None = None,
) -> list[dict]:
    """Build and persist all Gold analytics tables."""
    configure_logging()

    provider = storage_provider or create_storage_provider()
    current_batch = batch_id or find_latest_silver_batch(
        silver_root=silver_root,
        storage_provider=provider,
    )

    logger.info("Starting Gold analytics: batch=%s", current_batch)

    datasets = load_silver_datasets(
        batch_id=current_batch,
        silver_root=silver_root,
        storage_provider=provider,
    )
    tables = build_gold_tables(datasets)
    results = write_gold_tables(
        tables=tables,
        batch_id=current_batch,
        gold_root=gold_root,
        storage_provider=provider,
    )

    print("\nGOLD ANALYTICS SUMMARY")
    print("=" * 78)
    print(f"Batch ID: {current_batch}")
    print(f"Gold tables created: {len(results)}")
    print("-" * 78)

    for result in results:
        print(
            f"{result['table_name']:<30}"
            f" rows={result['row_count']:>10,}"
            f" columns={result['column_count']:>4}"
        )

    print("=" * 78)
    print("GOLD ANALYTICS COMPLETED")

    return results


if __name__ == "__main__":
    run_gold_analytics()
