"""Command-line entry point for the banking recovery workflow."""

import argparse
import json
import logging
from typing import Any

from config.settings import RECOVERY_DATA_DIR
from src.monitoring.notification_factory import create_notification_provider
from src.monitoring.notification_service import NotificationService
from src.monitoring.notification_store import NotificationStore
from src.orchestration.workflow_engine import (
    BankingRecoveryWorkflow,
    WorkflowExecutionError,
)


def parse_arguments() -> argparse.Namespace:
    """Parse workflow command-line arguments."""
    parser = argparse.ArgumentParser(
        description="Run the self-healing banking data recovery workflow."
    )
    parser.add_argument(
        "--batch-id",
        default=None,
        help="Optional Silver batch ID. Defaults to the latest common batch.",
    )
    parser.add_argument(
        "--simulate-failures",
        action="store_true",
        help="Inject controlled data quality failures for demonstration.",
    )
    return parser.parse_args()


def create_workflow_notification_service() -> NotificationService:
    """Create a configured notification service with persistent history."""
    notification_store = NotificationStore(RECOVERY_DATA_DIR / "monitoring" / "notifications.jsonl")

    notification_provider = create_notification_provider()

    return NotificationService(
        provider=notification_provider,
        store=notification_store,
    )


def print_summary(workflow: Any, investigation_method: str = "unknown") -> None:
    """Print a readable summary of workflow execution."""
    print("\n" + "=" * 70)
    print("SELF-HEALING BANKING RECOVERY WORKFLOW")
    print("=" * 70)

    print(f"Workflow ID:          {workflow.workflow_id}")
    print(f"Batch ID:             {workflow.batch_id}")
    print(f"Status:               {workflow.status.value}")
    print(f"Current stage:        {workflow.current_stage}")
    print(f"Investigation method: {investigation_method}")
    print(f"Detected incidents:  {len(workflow.incident_ids)}")
    print(f"Repair proposals:     {len(workflow.repair_ids)}")

    print("\nINCIDENT IDS")
    print("-" * 70)
    for incident_id in workflow.incident_ids:
        print(f"  - {incident_id}")

    print("\nREPAIR PROPOSAL IDS")
    print("-" * 70)
    for repair_id in workflow.repair_ids:
        print(f"  - {repair_id}")

    print("\nREPORTS")
    print("-" * 70)
    print(f"Investigation report: {workflow.investigation_report}")
    print(f"Proposals report:     {workflow.proposals_report}")

    proposal_results = workflow.stage_results.get("repair_proposals", {})
    status_counts = proposal_results.get("status_counts", {})
    print(f"\nProposal statuses: {json.dumps(status_counts, sort_keys=True)}")

    print(f"Automatic approval:  {proposal_results.get('automatic_approval', False)}")

    notification_results = workflow.stage_results.get("notifications")

    if notification_results:
        print("\nNOTIFICATIONS")
        print("-" * 70)
        print(f"Attempted: {notification_results.get('attempted', 0)}")
        print(f"Submitted: {notification_results.get('submitted', 0)}")
        print(f"Failed:    {notification_results.get('failed', 0)}")

        for notification_error in notification_results.get("errors", []):
            print(
                "  Notification error: "
                f"{notification_error.get('method')}: "
                f"{notification_error.get('error')}"
            )

    if workflow.error:
        print(f"\nWorkflow error: {workflow.error}")

    print("=" * 70)


def main() -> int:
    """Run the recovery workflow and return a process exit code."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(message)s",
    )

    args = parse_arguments()

    try:
        notification_service = create_workflow_notification_service()

        engine = BankingRecoveryWorkflow(
            notification_service=notification_service,
        )

    except Exception as error:
        logging.exception("Could not initialize workflow dependencies.")
        print(f"\nWorkflow initialization failed: {type(error).__name__}: {error}")
        return 1

    investigation_method = engine.investigation_method

    print(f"\nConfigured investigation provider: {investigation_method}")
    print(f"Configured notification provider: {type(notification_service.provider).__name__}")

    try:
        workflow = engine.run(
            batch_id=args.batch_id,
            simulate_failures=args.simulate_failures,
        )
    except WorkflowExecutionError as exc:
        print_summary(exc.workflow, investigation_method)
        return 1

    print_summary(workflow, investigation_method)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
