import logging
from pathlib import Path

import pandas as pd

from config.data_config import BANKING_DATA_DIR, DATASET_SIZES, RANDOM_SEED
from src.generators.account_generator import generate_accounts
from src.generators.branch_generator import generate_branches
from src.generators.customer_generator import generate_customers
from src.generators.loan_generator import generate_loans
from src.generators.payment_generator import generate_payments
from src.generators.transaction_generator import generate_transactions

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)

logger = logging.getLogger(__name__)


def save_dataset(
    dataframe: pd.DataFrame,
    dataset_name: str,
) -> Path:
    output_directory = BANKING_DATA_DIR / dataset_name
    output_directory.mkdir(parents=True, exist_ok=True)

    output_path = output_directory / f"{dataset_name}.parquet"

    dataframe.to_parquet(
        output_path,
        index=False,
        compression="snappy",
    )

    size_mb = output_path.stat().st_size / (1024 * 1024)

    logger.info(
        "Saved %s | Rows: %s | Columns: %s | Size: %.2f MB",
        dataset_name,
        len(dataframe),
        len(dataframe.columns),
        size_mb,
    )

    return output_path


def run_generation() -> None:
    logger.info("Starting banking data generation.")
    logger.info("Random seed: %s", RANDOM_SEED)

    # 1. Branches
    branches = generate_branches(DATASET_SIZES["branches"])
    branch_ids = branches["branch_id"].to_numpy()

    save_dataset(branches, "branches")

    # 2. Customers
    customers = generate_customers(
        DATASET_SIZES["customers"],
        branch_ids=branch_ids,
    )

    customer_ids = customers["customer_id"].to_numpy()

    save_dataset(customers, "customers")

    # 3. Accounts
    accounts = generate_accounts(
        DATASET_SIZES["accounts"],
        customer_ids=customer_ids,
        branch_ids=branch_ids,
    )

    account_ids = accounts["account_id"].to_numpy()

    save_dataset(accounts, "accounts")

    # 4. Transactions
    transactions = generate_transactions(
        DATASET_SIZES["transactions"],
        account_ids=account_ids,
    )

    transaction_ids = transactions["transaction_id"].to_numpy()
    transaction_amounts = transactions["amount"].to_numpy()

    save_dataset(transactions, "transactions")

    # 5. Loans
    loans = generate_loans(
        DATASET_SIZES["loans"],
        customer_ids=customer_ids,
        account_ids=account_ids,
    )

    save_dataset(loans, "loans")

    # 6. Payments
    payments = generate_payments(
        DATASET_SIZES["payments"],
        transaction_ids=transaction_ids,
        transaction_amounts=transaction_amounts,
    )

    save_dataset(payments, "payments")

    logger.info("Banking data generation completed successfully.")

    print("\n" + "=" * 65)
    print("BANKING DATA GENERATION SUMMARY")
    print("=" * 65)

    for dataset_name, expected_count in DATASET_SIZES.items():
        path = BANKING_DATA_DIR / dataset_name / f"{dataset_name}.parquet"

        actual_count = len(pd.read_parquet(path, columns=None))

        print(
            f"{dataset_name.upper():20} Expected: {expected_count:>10,} Actual: {actual_count:>10,}"
        )

    print("=" * 65)
    print(f"Output directory: {BANKING_DATA_DIR}")
    print("=" * 65)


if __name__ == "__main__":
    run_generation()
