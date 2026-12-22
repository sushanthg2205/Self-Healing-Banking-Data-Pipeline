"""Manage human approval and execution of banking recovery workflows."""

import argparse
from typing import Any

from src.code_repair.recovery_service import RepairRecoveryService
from src.orchestration.approval_service import (
    WorkflowApprovalError,
    WorkflowApprovalService,
)
from src.orchestration.models import WorkflowStatus


def build_parser() -> argparse.ArgumentParser:
    """Build the workflow approval command-line interface."""
    parser = argparse.ArgumentParser(
        description="Manage human approval and controlled workflow recovery."
    )

    subparsers = parser.add_subparsers(
        dest="command",
        required=True,
    )

    subparsers.add_parser(
        "list",
        help="List workflows waiting for approval.",
    )

    show_parser = subparsers.add_parser(
        "show",
        help="Show workflow details and repair proposal statuses.",
    )
    show_parser.add_argument("workflow_id")

    approve_parser = subparsers.add_parser(
        "approve",
        help="Approve one validated repair proposal.",
    )
    approve_parser.add_argument("workflow_id")
    approve_parser.add_argument("repair_id")
    approve_parser.add_argument("--actor", required=True)
    approve_parser.add_argument("--reason", required=True)

    execute_parser = subparsers.add_parser(
        "execute",
        help="Apply approved repairs and run verification.",
    )
    execute_parser.add_argument("workflow_id")
    execute_parser.add_argument("--actor", required=True)
    execute_parser.add_argument(
        "--test-paths",
        nargs="+",
        default=None,
        help="Project-relative pytest paths. Defaults to tests.",
    )
    execute_parser.add_argument(
        "--confirm",
        action="store_true",
        help="Explicitly authorize execution of approved repairs.",
    )

    return parser


def print_workflow_summary(workflow: Any) -> None:
    """Display workflow metadata and its repair proposal statuses."""
    print("\n" + "=" * 65)
    print("BANKING RECOVERY WORKFLOW")
    print("=" * 65)
    print("Workflow ID:", workflow.workflow_id)
    print("Batch ID:", workflow.batch_id)
    print("Status:", workflow.status.value)
    print("Current stage:", workflow.current_stage)
    print("Incidents:", len(workflow.incident_ids))
    print("Repair proposals:", len(workflow.repair_ids))

    print("\nRepair proposals:")

    recovery_service = RepairRecoveryService()

    if not workflow.repair_ids:
        print("  No repair proposals.")
    else:
        for repair_id in workflow.repair_ids:
            try:
                proposal = recovery_service.get_proposal(repair_id)
                print(
                    f"  {repair_id} | {proposal.status.value} | "
                    f"{proposal.rule_id} | {proposal.dataset_name}"
                )
            except (KeyError, ValueError) as error:
                print(f"  {repair_id} | Unable to load: {error}")

    print("\nError:", workflow.error or "None")
    print("=" * 65)


def execute_command(
    args: argparse.Namespace,
    service: WorkflowApprovalService | None = None,
) -> int:
    """Execute one CLI operation."""
    if args.command == "execute" and not args.confirm:
        print("Execution blocked: pass --confirm to authorize repair application.")
        return 2

    approval_service = service or WorkflowApprovalService()

    if args.command == "list":
        workflows = approval_service.list_waiting_workflows()

        print("\nWORKFLOWS WAITING FOR APPROVAL")
        print("=" * 65)

        if not workflows:
            print("No workflows are waiting for approval.")
            return 0

        for workflow in workflows:
            print(
                f"{workflow['workflow_id']} | "
                f"{workflow['batch_id']} | "
                f"{len(workflow['repair_ids'])} repair proposals"
            )

        return 0

    if args.command == "show":
        workflow = approval_service.get_workflow(args.workflow_id)
        print_workflow_summary(workflow)
        return 0

    if args.command == "approve":
        proposal = approval_service.approve_proposal(
            workflow_id=args.workflow_id,
            repair_id=args.repair_id,
            actor=args.actor,
            reason=args.reason,
        )

        print("\nREPAIR APPROVAL RECORDED")
        print("Workflow ID:", args.workflow_id)
        print("Repair ID:", proposal.repair_id)
        print("Status:", proposal.status.value)
        print("Approved by:", proposal.approved_by)
        print("Applied automatically: No")
        return 0

    if args.command == "execute":
        workflow = approval_service.execute_approved_repairs(
            workflow_id=args.workflow_id,
            actor=args.actor,
            test_paths=args.test_paths,
        )

        print_workflow_summary(workflow)

        if workflow.status == WorkflowStatus.FAILED:
            print("\nExecution failed:", workflow.error)
            return 1

        if workflow.status == WorkflowStatus.COMPLETED:
            print("\nAll workflow repairs passed verification.")

        elif workflow.status == WorkflowStatus.WAITING_FOR_APPROVAL:
            print("\nSome proposals still require human approval.")

        return 0

    return 2


def main() -> int:
    """Run the workflow approval CLI."""
    parser = build_parser()
    args = parser.parse_args()

    try:
        return execute_command(args)

    except (
        WorkflowApprovalError,
        KeyError,
        ValueError,
        FileNotFoundError,
        OSError,
    ) as error:
        print(f"ERROR: {error}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
