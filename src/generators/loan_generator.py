import numpy as np
import pandas as pd

from config.data_config import LOAN_STATUSES, LOAN_TYPES, RANDOM_SEED


def generate_loans(
    count: int = 50_000,
    customer_ids: list[str] | None = None,
    account_ids: list[str] | None = None,
) -> pd.DataFrame:
    rng = np.random.default_rng(RANDOM_SEED + 4)

    if (
        customer_ids is None
        or len(customer_ids) == 0
        or account_ids is None
        or len(account_ids) == 0
    ):
        raise ValueError("Customer IDs and account IDs are required.")

    principal = np.round(
        rng.uniform(50_000, 5_000_000, size=count),
        2,
    )

    return pd.DataFrame(
        {
            "loan_id": [f"LOAN{i:08d}" for i in range(1, count + 1)],
            "customer_id": rng.choice(customer_ids, size=count),
            "account_id": rng.choice(account_ids, size=count),
            "loan_type": rng.choice(LOAN_TYPES, size=count),
            "principal_amount": principal,
            "interest_rate": np.round(rng.uniform(6.0, 18.0, size=count), 2),
            "loan_term_months": rng.choice(
                [12, 24, 36, 60, 120, 180, 240],
                size=count,
            ),
            "outstanding_amount": np.round(
                principal * rng.uniform(0.0, 1.0, size=count),
                2,
            ),
            "loan_status": rng.choice(
                LOAN_STATUSES,
                size=count,
                p=[0.85, 0.12, 0.03],
            ),
            "created_at": pd.Timestamp("2022-01-01")
            + pd.to_timedelta(rng.integers(0, 1095, size=count), unit="D"),
        }
    )
