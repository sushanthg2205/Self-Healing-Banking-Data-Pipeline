import numpy as np
import pandas as pd

from config.data_config import PAYMENT_STATUSES, RANDOM_SEED


def generate_payments(
    count: int = 200_000,
    transaction_ids: np.ndarray | None = None,
    transaction_amounts: np.ndarray | None = None,
) -> pd.DataFrame:
    rng = np.random.default_rng(RANDOM_SEED + 5)

    if transaction_ids is None or transaction_amounts is None:
        raise ValueError("Transaction IDs and amounts are required.")

    if len(transaction_ids) == 0:
        raise ValueError("At least one transaction is required.")

    if len(transaction_ids) != len(transaction_amounts):
        raise ValueError("Transaction IDs and amounts must have equal lengths.")

    selected_indices = rng.integers(0, len(transaction_ids), size=count)

    return pd.DataFrame(
        {
            "payment_id": [f"PAY{i:09d}" for i in range(1, count + 1)],
            "transaction_id": transaction_ids[selected_indices],
            "payment_amount": transaction_amounts[selected_indices],
            "payment_status": rng.choice(
                PAYMENT_STATUSES,
                size=count,
                p=[0.94, 0.04, 0.02],
            ),
            "payment_method": rng.choice(
                ["UPI", "NEFT", "RTGS", "CARD", "NET_BANKING"],
                size=count,
            ),
            "payment_timestamp": pd.Timestamp("2025-01-01")
            + pd.to_timedelta(
                rng.integers(0, 365 * 24 * 60 * 60, size=count),
                unit="s",
            ),
        }
    )
