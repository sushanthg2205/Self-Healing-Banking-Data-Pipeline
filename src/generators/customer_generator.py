"""Generate synthetic banking customer records."""

import numpy as np
import pandas as pd

from config.data_config import CUSTOMER_STATUSES, RANDOM_SEED

FIRST_NAMES = [
    "Aarav",
    "Arjun",
    "Rahul",
    "Rohit",
    "Vikram",
    "Ananya",
    "Priya",
    "Sneha",
    "Kavya",
    "Meera",
    "Aditya",
    "Kiran",
    "Sanjay",
    "Neha",
    "Divya",
]

LAST_NAMES = [
    "Sharma",
    "Reddy",
    "Patel",
    "Kumar",
    "Rao",
    "Gupta",
    "Verma",
    "Singh",
    "Nair",
    "Iyer",
]


def validate_branch_ids(branch_ids: list[str] | None) -> list[str]:
    """Validate and return a safe list of unique branch identifiers."""
    if branch_ids is None:
        raise ValueError("At least one branch ID is required.")

    validated_ids = list(branch_ids)

    if not validated_ids:
        raise ValueError("At least one branch ID is required.")

    if any(not isinstance(branch_id, str) for branch_id in validated_ids):
        raise ValueError("Every branch ID must be a non-null string.")

    if any(not branch_id.strip() for branch_id in validated_ids):
        raise ValueError("Branch IDs must not be empty or whitespace-only.")

    if any(branch_id != branch_id.strip() for branch_id in validated_ids):
        raise ValueError("Branch IDs must not contain leading or trailing whitespace.")

    if len(validated_ids) != len(set(validated_ids)):
        raise ValueError("Branch IDs must be unique.")

    return validated_ids


def generate_customers(
    count: int = 100_000,
    branch_ids: list[str] | None = None,
) -> pd.DataFrame:
    """Generate synthetic customers linked to valid supplied branch IDs."""
    validated_branch_ids = validate_branch_ids(branch_ids)
    rng = np.random.default_rng(RANDOM_SEED + 1)

    first = rng.choice(FIRST_NAMES, size=count)
    last = rng.choice(LAST_NAMES, size=count)

    customer_ids = [f"CUST{i:07d}" for i in range(1, count + 1)]

    return pd.DataFrame(
        {
            "customer_id": customer_ids,
            "first_name": first,
            "last_name": last,
            "email": [f"{cid.lower()}@example.com" for cid in customer_ids],
            "phone": [
                f"9{number:09d}" for number in rng.integers(100000000, 999999999, size=count)
            ],
            "date_of_birth": pd.to_datetime(
                rng.integers(
                    pd.Timestamp("1960-01-01").value // 10**9,
                    pd.Timestamp("2005-01-01").value // 10**9,
                    size=count,
                ),
                unit="s",
            ),
            "branch_id": rng.choice(validated_branch_ids, size=count),
            "customer_status": rng.choice(CUSTOMER_STATUSES, size=count, p=[0.95, 0.05]),
            "created_at": pd.Timestamp("2020-01-01")
            + pd.to_timedelta(rng.integers(0, 2190, size=count), unit="D"),
        }
    )
