"""Investigate persisted banking data quality incidents."""

import argparse
import json

from config.lakehouse_config import LAKEHOUSE_LAYERS
from src.ai_investigator.investigator import BankingIncidentInvestigator
from src.ai_investigator.report_writer import InvestigationReportWriter
from src.data_quality.incident_store import IncidentStore
from src.lakehouse.silver.transformation import find_common_batch_id


def run_investigation(
    batch_id: str | None = None,
    severity: str | None = None,
) -> dict:
    """Load incidents, investigate them, and persist a report."""
    if batch_id is None:
        batch_id = find_common_batch_id(LAKEHOUSE_LAYERS["silver"])

    print("\nBANKING INCIDENT INVESTIGATION")
    print("=" * 70)
    print(f"Silver batch: {batch_id}")

    store = IncidentStore()
    incidents = store.get_incidents(status="OPEN", severity=severity)

    print(f"Open incidents selected: {len(incidents)}")

    if not incidents:
        print("No matching open incidents were found.")
        return {
            "batch_id": batch_id,
            "investigations": 0,
            "report_path": None,
        }

    investigator = BankingIncidentInvestigator()
    investigations = investigator.investigate_many(incidents)

    print("\nINVESTIGATION RESULTS")
    print("=" * 70)

    for result in investigations:
        print(f"\nIncident: {result.incident_id}")
        print(f"Dataset: {result.dataset_name}")
        print(f"Rule: {result.rule_id}")
        print(f"Severity: {result.severity}")
        print(f"Root cause: {result.root_cause}")
        print(f"Confidence: {result.confidence}")
        print(f"Business impact: {result.business_impact}")
        print(f"Recommended actions: {len(result.recommended_actions)}")

    writer = InvestigationReportWriter()
    report_path = writer.write_report(investigations, batch_id)

    severity_counts = {}
    for result in investigations:
        severity_counts[result.severity] = severity_counts.get(result.severity, 0) + 1

    summary = {
        "batch_id": batch_id,
        "investigations": len(investigations),
        "severity_counts": severity_counts,
        "report_path": str(report_path),
    }

    print("\nINVESTIGATION SUMMARY")
    print("=" * 70)
    print(json.dumps(summary, indent=2))
    print("\nInvestigation report successfully written.")

    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Investigate persisted banking quality incidents.")
    parser.add_argument(
        "--batch-id",
        default=None,
        help="Silver batch ID. Defaults to the latest common batch.",
    )
    parser.add_argument(
        "--severity",
        choices=["CRITICAL", "HIGH", "MEDIUM", "LOW"],
        default=None,
        help="Optionally investigate only one severity level.",
    )

    args = parser.parse_args()
    run_investigation(
        batch_id=args.batch_id,
        severity=args.severity,
    )


if __name__ == "__main__":
    main()
