from config.settings import (
    BRONZE_DATA_DIR,
    GOLD_DATA_DIR,
    QUARANTINE_DATA_DIR,
    RAW_DATA_DIR,
    SILVER_DATA_DIR,
)

BANKING_RAW_DIR = RAW_DATA_DIR / "banking"

LAKEHOUSE_LAYERS = {
    "bronze": BRONZE_DATA_DIR / "banking",
    "silver": SILVER_DATA_DIR / "banking",
    "gold": GOLD_DATA_DIR / "banking",
    "quarantine": QUARANTINE_DATA_DIR / "banking",
}

BANKING_DATASETS = {
    "branches": {
        "primary_key": "branch_id",
        "foreign_keys": {},
    },
    "customers": {
        "primary_key": "customer_id",
        "foreign_keys": {
            "branch_id": "branches.branch_id",
        },
    },
    "accounts": {
        "primary_key": "account_id",
        "foreign_keys": {
            "customer_id": "customers.customer_id",
            "branch_id": "branches.branch_id",
        },
    },
    "transactions": {
        "primary_key": "transaction_id",
        "foreign_keys": {
            "account_id": "accounts.account_id",
        },
    },
    "loans": {
        "primary_key": "loan_id",
        "foreign_keys": {
            "customer_id": "customers.customer_id",
            "account_id": "accounts.account_id",
        },
    },
    "payments": {
        "primary_key": "payment_id",
        "foreign_keys": {
            "transaction_id": "transactions.transaction_id",
        },
    },
}

for layer_directory in LAKEHOUSE_LAYERS.values():
    for dataset_name in BANKING_DATASETS:
        (layer_directory / dataset_name).mkdir(
            parents=True,
            exist_ok=True,
        )

LAKEHOUSE_FORMAT = "parquet"
LAKEHOUSE_COMPRESSION = "zstd"
