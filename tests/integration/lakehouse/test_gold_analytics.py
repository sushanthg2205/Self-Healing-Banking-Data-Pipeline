import pandas as pd
import pytest

from src.lakehouse.gold.analytics import (
    build_gold_tables,
    find_latest_silver_batch,
    load_silver_datasets,
    write_gold_tables,
)
from src.storage.providers import LocalStorageProvider


@pytest.fixture
def sample_datasets():
    return {
        "branches": pd.DataFrame(
            {
                "branch_id": ["BR001", "BR002"],
                "branch_name": ["Hyderabad", "Bengaluru"],
                "city": ["Hyderabad", "Bengaluru"],
                "state": ["Telangana", "Karnataka"],
            }
        ),
        "customers": pd.DataFrame(
            {
                "customer_id": ["C001", "C002"],
                "branch_id": ["BR001", "BR002"],
            }
        ),
        "accounts": pd.DataFrame(
            {
                "account_id": ["A001", "A002"],
                "customer_id": ["C001", "C002"],
                "branch_id": ["BR001", "BR002"],
                "balance": [10000.0, 20000.0],
            }
        ),
        "transactions": pd.DataFrame(
            {
                "transaction_id": ["T001", "T002", "T003"],
                "account_id": ["A001", "A001", "A002"],
                "transaction_type": ["UPI", "NEFT", "UPI"],
                "transaction_status": ["SUCCESS", "FAILED", "SUCCESS"],
                "channel": ["MOBILE", "INTERNET", "MOBILE"],
                "amount": [1000.0, 500.0, 2000.0],
                "transaction_timestamp": pd.to_datetime(
                    [
                        "2026-12-20 10:00:00",
                        "2026-12-20 11:00:00",
                        "2026-12-21 12:00:00",
                    ]
                ),
            }
        ),
        "loans": pd.DataFrame(
            {
                "loan_id": ["L001"],
                "customer_id": ["C001"],
                "account_id": ["A001"],
                "loan_type": ["PERSONAL"],
                "loan_status": ["ACTIVE"],
                "principal_amount": [50000.0],
                "outstanding_amount": [30000.0],
                "interest_rate": [10.5],
                "loan_term_months": [36],
            }
        ),
        "payments": pd.DataFrame(
            {
                "payment_id": ["P001", "P002"],
                "transaction_id": ["T001", "T003"],
                "payment_amount": [1000.0, 2000.0],
                "payment_status": ["SUCCESS", "FAILED"],
            }
        ),
    }


def test_build_gold_tables_creates_all_six_tables(sample_datasets):
    tables = build_gold_tables(sample_datasets)

    expected = {
        "banking_kpis",
        "customer_analytics",
        "transaction_analytics",
        "loan_analytics",
        "branch_analytics",
        "daily_transaction_summary",
    }

    assert set(tables) == expected


def test_banking_kpis_calculations(sample_datasets):
    tables = build_gold_tables(sample_datasets)
    kpis = tables["banking_kpis"].iloc[0]

    assert kpis["total_branches"] == 2
    assert kpis["total_customers"] == 2
    assert kpis["total_accounts"] == 2
    assert kpis["total_transactions"] == 3
    assert kpis["successful_transactions"] == 2
    assert kpis["failed_transactions"] == 1
    assert kpis["total_transaction_amount"] == 3500.0
    assert kpis["successful_transaction_amount"] == 3000.0
    assert kpis["total_account_balance"] == 30000.0
    assert kpis["total_loans"] == 1
    assert kpis["total_loan_outstanding"] == 30000.0
    assert kpis["total_payments"] == 2


def test_customer_analytics_calculations(sample_datasets):
    tables = build_gold_tables(sample_datasets)
    customers = tables["customer_analytics"].set_index("customer_id")

    assert customers.loc["C001", "account_count"] == 1
    assert customers.loc["C001", "transaction_count"] == 2
    assert customers.loc["C001", "total_transaction_amount"] == 1500.0
    assert customers.loc["C001", "loan_count"] == 1
    assert customers.loc["C002", "loan_count"] == 0


def test_daily_transaction_summary(sample_datasets):
    tables = build_gold_tables(sample_datasets)
    daily = tables["daily_transaction_summary"]

    assert len(daily) == 2
    assert daily["transaction_count"].sum() == 3
    assert daily["successful_transaction_count"].sum() == 2
    assert daily["failed_transaction_count"].sum() == 1


def test_branch_analytics_does_not_duplicate_transactions(sample_datasets):
    tables = build_gold_tables(sample_datasets)
    branches = tables["branch_analytics"].set_index("branch_id")

    assert branches.loc["BR001", "customer_count"] == 1
    assert branches.loc["BR001", "account_count"] == 1
    assert branches.loc["BR001", "transaction_count"] == 2
    assert branches.loc["BR001", "total_transaction_amount"] == 1500.0


def test_write_gold_tables_creates_parquet_and_manifests(
    sample_datasets,
    tmp_path,
):
    tables = build_gold_tables(sample_datasets)

    results = write_gold_tables(
        tables=tables,
        batch_id="batch_gold_test",
        gold_root=tmp_path,
    )

    assert len(results) == 6

    for result in results:
        assert result["row_count"] > 0

        table_directory = tmp_path / result["table_name"] / "batch_id=batch_gold_test"

        parquet_file = table_directory / f"{result['table_name']}.parquet"
        manifest_file = table_directory / "manifest.json"

        assert parquet_file.exists()
        assert manifest_file.exists()

        restored = pd.read_parquet(parquet_file)
        assert len(restored) == result["row_count"]


def test_build_gold_tables_rejects_missing_dataset(sample_datasets):
    incomplete = sample_datasets.copy()
    incomplete.pop("payments")

    with pytest.raises(ValueError, match="Missing Silver datasets"):
        build_gold_tables(incomplete)


def test_write_gold_tables_supports_injected_storage_provider(
    sample_datasets,
    tmp_path,
):
    provider = LocalStorageProvider()
    tables = build_gold_tables(sample_datasets)

    results = write_gold_tables(
        tables=tables,
        batch_id="batch_provider_test",
        gold_root=tmp_path,
        storage_provider=provider,
    )

    assert len(results) == 6

    for result in results:
        table_directory = tmp_path / result["table_name"] / "batch_id=batch_provider_test"
        parquet_file = table_directory / f"{result['table_name']}.parquet"
        manifest_file = table_directory / "manifest.json"

        assert provider.exists(parquet_file)
        assert provider.exists(manifest_file)

        restored = provider.read_parquet(parquet_file)
        manifest = provider.read_json(manifest_file)

        assert len(restored) == result["row_count"]
        assert manifest["table_name"] == result["table_name"]


def test_load_silver_datasets_supports_injected_storage_provider(
    sample_datasets,
    tmp_path,
):
    provider = LocalStorageProvider()
    batch_id = "batch_silver_provider_test"

    for name, dataframe in sample_datasets.items():
        path = tmp_path / name / f"batch_id={batch_id}" / f"{name}.parquet"
        provider.write_parquet(dataframe, path)

    restored = load_silver_datasets(
        batch_id=batch_id,
        silver_root=tmp_path,
        storage_provider=provider,
    )

    assert set(restored) == set(sample_datasets)

    for name in sample_datasets:
        assert len(restored[name]) == len(sample_datasets[name])


def test_load_silver_datasets_rejects_missing_dataset(
    tmp_path,
):
    provider = LocalStorageProvider()

    with pytest.raises(FileNotFoundError, match="Silver dataset not found"):
        load_silver_datasets(
            batch_id="batch_missing",
            silver_root=tmp_path,
            storage_provider=provider,
        )


def test_find_latest_silver_batch_uses_storage_provider(
    sample_datasets,
    tmp_path,
):
    provider = LocalStorageProvider()

    batch_ids = [
        "batch_20261220T100000Z_aaaa1111",
        "batch_20261221T100000Z_bbbb2222",
    ]

    for batch_id in batch_ids:
        for name, dataframe in sample_datasets.items():
            path = tmp_path / name / f"batch_id={batch_id}" / f"{name}.parquet"
            provider.write_parquet(dataframe, path)

    latest = find_latest_silver_batch(
        silver_root=tmp_path,
        storage_provider=provider,
    )

    assert latest == batch_ids[1]


def test_find_latest_silver_batch_rejects_missing_dataset(
    tmp_path,
):
    provider = LocalStorageProvider()

    with pytest.raises(FileNotFoundError, match="No Silver batch found"):
        find_latest_silver_batch(
            silver_root=tmp_path,
            storage_provider=provider,
        )


def test_find_latest_silver_batch_rejects_no_common_batch(
    sample_datasets,
    tmp_path,
):
    provider = LocalStorageProvider()

    for index, name in enumerate(sample_datasets):
        batch_id = f"batch_test_{index}"

        path = tmp_path / name / f"batch_id={batch_id}" / f"{name}.parquet"
        provider.write_parquet(sample_datasets[name], path)

    with pytest.raises(ValueError, match="No common Silver batch found"):
        find_latest_silver_batch(
            silver_root=tmp_path,
            storage_provider=provider,
        )
