"""Run banking data quality checks and persist detected incidents."""

import argparse
import logging

import pandas as pd

from config.lakehouse_config import LAKEHOUSE_LAYERS
from src.data_quality.incident_store import IncidentStore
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


def load_silver_datasets(batch_id: str) -> dict[str, pd.DataFrame]:
    """Load all six datasets from a common Silver batch."""
    datasets = {}

    for dataset_name in DATASET_NAMES:
        path = (
            LAKEHOUSE_LAYERS["silver"]
            / dataset_name
            / f"batch_id={batch_id}"
            / f"{dataset_name}.parquet"
        )

        if not path.exists():
            raise FileNotFoundError(f"Silver dataset file not found: {path}")

        datasets[dataset_name] = pd.read_parquet(path)

        print(f"Loaded {dataset_name:<15} {len(datasets[dataset_name]):>10,} rows")

    return datasets


def inject_controlled_failures(
    datasets: dict[str, pd.DataFrame],
) -> dict[str, pd.DataFrame]:
    """Inject known failures into copies without modifying Silver data."""
    corrupted = {name: dataframe.copy(deep=True) for name, dataframe in datasets.items()}

    corrupted["customers"].loc[0, "branch_id"] = "BR_INVALID_SIM"
    corrupted["customers"].loc[1, "email"] = None

    corrupted["accounts"].loc[0, "balance"] = -123.45

    corrupted["transactions"].loc[0, "amount"] = 0.0
    corrupted["transactions"].loc[1, "transaction_status"] = "UNKNOWN_SIM"

    corrupted["payments"].loc[2, "payment_id"] = corrupted["payments"].loc[3, "payment_id"]
    corrupted["payments"].loc[0, "payment_amount"] = -50.0
    corrupted["payments"].loc[1, "payment_status"] = "UNKNOWN_SIM"

    return corrupted


def prepare_incident_records(incidents, rules) -> list[dict]:
    """Add rule metadata required by the persistent incident store."""
    rules_by_id = {rule.rule_id: rule for rule in rules}
    records = []

    for incident in incidents:
        record = incident.to_dict()

        rule_id = record["rule_id"]
        if rule_id not in rules_by_id:
            raise ValueError(f"Unknown quality rule ID: {rule_id}")

        record["rule_type"] = rules_by_id[rule_id].rule_type
        records.append(record)

    return records


def run_monitoring(
    batch_id: str | None = None,
    simulate_failures: bool = False,
) -> dict:
    """Run quality monitoring and persist the resulting incidents."""
    if batch_id is None:
        batch_id = find_common_batch_id(LAKEHOUSE_LAYERS["silver"])

    print("\nBANKING DATA QUALITY MONITOR")
    print("=" * 65)
    print(f"Silver batch: {batch_id}")
    print(f"Failure simulation: {simulate_failures}")

    datasets = load_silver_datasets(batch_id)

    if simulate_failures:
        datasets = inject_controlled_failures(datasets)
        print("\nControlled failures injected into in-memory copies.")

    rules = build_default_rules()

    print("\nRUNNING QUALITY RULES")
    print("=" * 65)

    incidents = run_quality_checks(datasets, rules)
    summary = summarize_incidents(incidents)

    print(f"Rules evaluated: {len(rules)}")
    print(f"Incidents detected: {summary['total_incidents']}")
    print(f"Affected rows: {summary['total_affected_rows']}")
    print(f"Severity counts: {summary['severity_counts']}")

    incident_records = prepare_incident_records(incidents, rules)

    store = IncidentStore()
    persistence = store.save_incidents(incident_records)

    print("\nINCIDENT STORE RESULTS")
    print("=" * 65)
    print(f"New incidents inserted: {persistence['inserted']}")
    print(f"Duplicate incidents skipped: {persistence['skipped']}")
    print(f"Total stored incidents: {persistence['total']}")
    print(f"JSONL location: {store.jsonl_path}")
    print(f"Parquet location: {store.parquet_path}")

    return {
        "batch_id": batch_id,
        "quality_summary": summary,
        "persistence": persistence,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run banking data quality monitoring.")

    parser.add_argument(
        "--batch-id",
        default=None,
        help="Silver batch ID. Defaults to the latest common batch.",
    )

    parser.add_argument(
        "--simulate-failures",
        action="store_true",
        help="Inject controlled failures into in-memory dataset copies.",
    )

    args = parser.parse_args()

    run_monitoring(
        batch_id=args.batch_id,
        simulate_failures=args.simulate_failures,
    )


if __name__ == "__main__":
    main()
