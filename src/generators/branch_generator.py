import numpy as np
import pandas as pd

from config.data_config import RANDOM_SEED

INDIAN_CITIES = [
    ("Hyderabad", "Telangana"),
    ("Bengaluru", "Karnataka"),
    ("Chennai", "Tamil Nadu"),
    ("Mumbai", "Maharashtra"),
    ("Pune", "Maharashtra"),
    ("Delhi", "Delhi"),
    ("Kolkata", "West Bengal"),
    ("Ahmedabad", "Gujarat"),
    ("Jaipur", "Rajasthan"),
    ("Kochi", "Kerala"),
    ("Lucknow", "Uttar Pradesh"),
    ("Bhopal", "Madhya Pradesh"),
]


def generate_branches(count: int = 500) -> pd.DataFrame:
    rng = np.random.default_rng(RANDOM_SEED)

    cities = rng.integers(0, len(INDIAN_CITIES), size=count)

    selected = [INDIAN_CITIES[index] for index in cities]

    return pd.DataFrame(
        {
            "branch_id": [f"BR{i:05d}" for i in range(1, count + 1)],
            "branch_name": [f"{city} Branch {i}" for i, (city, _) in enumerate(selected, 1)],
            "city": [city for city, _ in selected],
            "state": [state for _, state in selected],
            "ifsc_code": [f"SHBK0{i:06d}" for i in range(1, count + 1)],
            "is_active": rng.choice([True, False], size=count, p=[0.95, 0.05]),
            "created_at": pd.Timestamp("2024-01-01")
            + pd.to_timedelta(rng.integers(0, 730, size=count), unit="D"),
        }
    )
