import numpy as np
import pandas as pd

from config.data_config import ACCOUNT_STATUSES, ACCOUNT_TYPES, RANDOM_SEED


def generate_accounts(
    count: int = 150_000,
    customer_ids: list[str] | None = None,
    branch_ids: list[str] | None = None,
) -> pd.DataFrame:
    rng = np.random.default_rng(RANDOM_SEED + 2)

    if customer_ids is None or len(customer_ids) == 0 or branch_ids is None or len(branch_ids) == 0:
        raise ValueError("Customer IDs and branch IDs are required.")

    account_numbers = [f"5000{i:012d}" for i in range(1, count + 1)]

    return pd.DataFrame(
        {
            "account_id": [f"ACC{i:08d}" for i in range(1, count + 1)],
            "account_number": account_numbers,
            "customer_id": rng.choice(customer_ids, size=count),
            "branch_id": rng.choice(branch_ids, size=count),
            "account_type": rng.choice(
                ACCOUNT_TYPES,
                size=count,
                p=[0.65, 0.15, 0.15, 0.05],
            ),
            "balance": np.round(rng.uniform(500, 2_000_000, size=count), 2),
            "currency": "INR",
            "account_status": rng.choice(
                ACCOUNT_STATUSES,
                size=count,
                p=[0.92, 0.05, 0.03],
            ),
            "opened_at": pd.Timestamp("2018-01-01")
            + pd.to_timedelta(rng.integers(0, 2920, size=count), unit="D"),
        }
    )
