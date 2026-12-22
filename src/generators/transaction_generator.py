import numpy as np
import pandas as pd

from config.data_config import RANDOM_SEED, TRANSACTION_TYPES


def generate_transactions(
    count: int = 1_000_000,
    account_ids: list[str] | None = None,
) -> pd.DataFrame:
    rng = np.random.default_rng(RANDOM_SEED + 3)

    if account_ids is None or len(account_ids) == 0:
        raise ValueError("Account IDs are required.")

    amounts = np.round(
        rng.lognormal(mean=7.0, sigma=1.0, size=count),
        2,
    )

    amounts = np.clip(amounts, 1.0, 5_000_000.0)

    return pd.DataFrame(
        {
            "transaction_id": [f"TXN{i:010d}" for i in range(1, count + 1)],
            "account_id": rng.choice(account_ids, size=count),
            "transaction_type": rng.choice(TRANSACTION_TYPES, size=count),
            "amount": amounts,
            "currency": "INR",
            "transaction_status": rng.choice(
                ["SUCCESS", "PENDING", "FAILED"],
                size=count,
                p=[0.94, 0.04, 0.02],
            ),
            "transaction_timestamp": pd.Timestamp("2025-01-01")
            + pd.to_timedelta(
                rng.integers(0, 365 * 24 * 60 * 60, size=count),
                unit="s",
            ),
            "channel": rng.choice(
                ["MOBILE", "INTERNET", "ATM", "BRANCH", "POS"],
                size=count,
            ),
        }
    )
