"""Simulate banking data quality failures without modifying source data."""

import logging

import pandas as pd

from config.lakehouse_config import LAKEHOUSE_LAYERS
from src.data_quality.monitor import run_quality_checks, summarize_incidents
from src.data_quality.rules import build_default_rules
from src.lakehouse.silver.transformation import find_common_batch_id

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)

DATASET_NAMES = [
    "branches",
    "customers",
    "accounts",
    "transactions",
    "loans",
    "payments",
]

EXPECTED_RULE_IDS = {
    "CU004",
    "CU005",
    "AC005",
    "TR004",
    "TR005",
    "PA002",
    "PA004",
    "PA005",
}


def load_silver_datasets(batch_id):
    """Load Silver datasets from Parquet files."""
    datasets = {}

    for name in DATASET_NAMES:
        path = LAKEHOUSE_LAYERS["silver"] / name / f"batch_id={batch_id}" / f"{name}.parquet"

        datasets[name] = pd.read_parquet(path)

        print(f"Loaded {name:<15} {len(datasets[name]):>10,} rows")

    return datasets


def inject_failures(datasets):
    """Create in-memory copies and inject controlled failures."""
    corrupted = {name: dataframe.copy(deep=True) for name, dataframe in datasets.items()}

    # 1. Customer references a nonexistent branch.
    corrupted["customers"].loc[0, "branch_id"] = "BR_INVALID_SIM"

    # 2. Customer email is missing.
    corrupted["customers"].loc[1, "email"] = None

    # 3. Account has a negative balance.
    corrupted["accounts"].loc[0, "balance"] = -123.45

    # 4. Transaction amount is zero.
    corrupted["transactions"].loc[0, "amount"] = 0.0

    # 5. Transaction status is invalid.
    corrupted["transactions"].loc[1, "transaction_status"] = "UNKNOWN_SIM"

    # 6. Duplicate payment identifier.
    corrupted["payments"].loc[2, "payment_id"] = corrupted["payments"].loc[3, "payment_id"]

    # 7. Payment amount is negative.
    corrupted["payments"].loc[0, "payment_amount"] = -50.0

    # 8. Payment status is invalid.
    corrupted["payments"].loc[1, "payment_status"] = "UNKNOWN_SIM"

    return corrupted


def main():
    """Run the controlled failure simulation."""
    batch_id = find_common_batch_id(LAKEHOUSE_LAYERS["silver"])

    print("\nSOURCE SILVER BATCH")
    print("=" * 65)
    print("Batch ID:", batch_id)

    original_datasets = load_silver_datasets(batch_id)

    print("\nINJECTING CONTROLLED FAILURES")
    print("=" * 65)

    corrupted_datasets = inject_failures(original_datasets)

    print("Injected 8 controlled failure scenarios.")
    print("Original Silver Parquet files were not modified.")

    print("\nRUNNING DATA QUALITY MONITOR")
    print("=" * 65)

    rules = build_default_rules()
    incidents = run_quality_checks(corrupted_datasets, rules)
    summary = summarize_incidents(incidents)

    print("\nFAILURE DETECTION SUMMARY")
    print("=" * 65)
    print("Rules evaluated:", len(rules))
    print("Expected incidents:", len(EXPECTED_RULE_IDS))
    print("Detected incidents:", summary["total_incidents"])
    print("Affected rows:", summary["total_affected_rows"])
    print("Severity counts:", summary["severity_counts"])
    print("Affected datasets:", summary["datasets_affected"])

    print("\nDETECTED INCIDENT DETAILS")
    print("=" * 65)

    detected_rule_ids = set()

    for incident in incidents:
        detected_rule_ids.add(incident.rule_id)

        print(
            f"\nIncident ID: {incident.incident_id}"
            f"\nDataset: {incident.dataset_name}"
            f"\nRule: {incident.rule_id}"
            f"\nSeverity: {incident.severity.value}"
            f"\nAffected rows: {incident.affected_rows}"
            f"\nEvidence: {incident.evidence}"
        )

    print("\nVALIDATING EXPECTED DETECTIONS")
    print("=" * 65)

    missing = EXPECTED_RULE_IDS - detected_rule_ids
    unexpected = detected_rule_ids - EXPECTED_RULE_IDS

    print("Missing expected rules:", sorted(missing))
    print("Unexpected detected rules:", sorted(unexpected))

    assert not missing, f"Some failures were not detected: {missing}"
    assert not unexpected, f"Unexpected incidents detected: {unexpected}"
    assert summary["total_incidents"] == 8
    assert summary["total_affected_rows"] == 9

    print("\nALL FAILURE SIMULATION CHECKS PASSED")
    print("Original Silver data remains unchanged.")


if __name__ == "__main__":
    main()
