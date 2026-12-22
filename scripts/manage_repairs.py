"""Command-line interface for controlled banking repair operations."""

import argparse
import json
import sys
from typing import Any

from src.code_repair.recovery_service import RepairRecoveryService


def print_json(data: Any) -> None:
    """Print structured data as readable JSON."""
    print(
        json.dumps(
            data,
            indent=2,
            ensure_ascii=False,
            default=str,
        )
    )


def build_parser() -> argparse.ArgumentParser:
    """Build the repair management command-line interface."""
    parser = argparse.ArgumentParser(description="Manage approval-gated banking code repairs.")

    commands = parser.add_subparsers(dest="command", required=True)

    list_parser = commands.add_parser(
        "list",
        help="List stored repair proposals.",
    )
    list_parser.add_argument(
        "--status",
        choices=[
            "DRAFT",
            "VALIDATED",
            "REJECTED",
            "APPROVED",
            "APPLIED",
            "ROLLED_BACK",
        ],
    )
    list_parser.add_argument("--incident-id")

    show_parser = commands.add_parser(
        "show",
        help="Display one repair proposal.",
    )
    show_parser.add_argument("repair_id")

    validate_parser = commands.add_parser(
        "validate",
        help="Validate a complete proposed Python source file.",
    )
    validate_parser.add_argument("repair_id")
    validate_parser.add_argument("--target-file", required=True)
    validate_parser.add_argument("--patch-file", required=True)

    approve_parser = commands.add_parser(
        "approve",
        help="Record human approval for a validated proposal.",
    )
    approve_parser.add_argument("repair_id")
    approve_parser.add_argument("--actor", required=True)
    approve_parser.add_argument("--reason", required=True)

    apply_parser = commands.add_parser(
        "apply",
        help="Apply an approved repair.",
    )
    apply_parser.add_argument("repair_id")
    apply_parser.add_argument("--actor", required=True)
    apply_parser.add_argument(
        "--confirm",
        action="store_true",
        help="Explicitly confirm source-file modification.",
    )

    verify_parser = commands.add_parser(
        "verify",
        help="Run automated tests after applying a repair.",
    )
    verify_parser.add_argument("repair_id")
    verify_parser.add_argument("--actor", required=True)
    verify_parser.add_argument(
        "--test-paths",
        nargs="+",
        default=["tests"],
        help="Project-relative pytest paths. Defaults to tests.",
    )

    rollback_parser = commands.add_parser(
        "rollback",
        help="Restore an applied repair from its backup.",
    )
    rollback_parser.add_argument("repair_id")
    rollback_parser.add_argument("--actor", required=True)
    rollback_parser.add_argument("--reason", required=True)
    rollback_parser.add_argument(
        "--confirm",
        action="store_true",
        help="Explicitly confirm restoration of the original file.",
    )

    return parser


def execute_command(args: argparse.Namespace) -> int:
    """Execute one repair management operation."""
    service = RepairRecoveryService()

    if args.command == "list":
        proposals = service.list_proposals(
            status=args.status,
            incident_id=args.incident_id,
        )

        print(f"Total proposals: {len(proposals)}")

        for proposal in proposals:
            print(
                f"{proposal.repair_id} | "
                f"{proposal.status.value} | "
                f"{proposal.rule_id} | "
                f"{proposal.dataset_name} | "
                f"{proposal.title}"
            )

        return 0

    if args.command == "show":
        proposal = service.get_proposal(args.repair_id)
        print_json(proposal.to_dict())
        return 0

    if args.command == "validate":
        proposal = service.validate_patch(
            repair_id=args.repair_id,
            target_file=args.target_file,
            patch_file=args.patch_file,
        )

        print("Repair ID:", proposal.repair_id)
        print("Status:", proposal.status.value)
        print("Validation passed:", proposal.validation.passed)

        if proposal.validation.errors:
            print("Validation errors:")
            for error in proposal.validation.errors:
                print("-", error)

        return 0 if proposal.validation.passed else 1

    if args.command == "approve":
        proposal = service.approve(
            repair_id=args.repair_id,
            actor=args.actor,
            reason=args.reason,
        )

        print("Repair approved.")
        print("Repair ID:", proposal.repair_id)
        print("Status:", proposal.status.value)
        print("Approved by:", proposal.approved_by)
        return 0

    if args.command == "apply":
        if not args.confirm:
            raise ValueError(
                "Applying modifies a project source file. "
                "Repeat the command with --confirm after reviewing the proposal."
            )

        proposal = service.apply(
            repair_id=args.repair_id,
            actor=args.actor,
        )

        print("Repair applied.")
        print("Repair ID:", proposal.repair_id)
        print("Status:", proposal.status.value)
        print("Target:", proposal.validated_target_file)
        print("Backup:", proposal.backup_file)
        print("Run the verify command separately to test this repair.")
        return 0

    if args.command == "verify":
        verification = service.verify(
            repair_id=args.repair_id,
            actor=args.actor,
            test_paths=args.test_paths,
        )

        print_json(verification.to_dict())

        if verification.status == "PASSED":
            return 0

        print(f"Verification did not pass. Rollback attempted: {verification.rollback_attempted}")
        print("Rollback succeeded:", verification.rollback_succeeded)
        return 1

    if args.command == "rollback":
        if not args.confirm:
            raise ValueError(
                "Rollback restores a project source file. "
                "Repeat the command with --confirm after reviewing the repair."
            )

        proposal = service.rollback(
            repair_id=args.repair_id,
            actor=args.actor,
            reason=args.reason,
        )

        print("Rollback completed.")
        print("Repair ID:", proposal.repair_id)
        print("Status:", proposal.status.value)
        print("Rolled back by:", proposal.rolled_back_by)
        return 0

    raise ValueError(f"Unsupported command: {args.command}")


def main() -> int:
    """Run the command-line application."""
    parser = build_parser()
    args = parser.parse_args()

    try:
        return execute_command(args)
    except (ValueError, KeyError, FileNotFoundError, OSError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
