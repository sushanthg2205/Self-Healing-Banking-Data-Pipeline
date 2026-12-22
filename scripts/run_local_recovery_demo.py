"""Run an isolated, human-approved local banking recovery demonstration."""

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from config.settings import Settings
from src.code_repair.models import RepairProposal, RepairStatus
from src.code_repair.recovery_service import RepairRecoveryService
from src.code_repair.repair_repository import RepairRepository
from src.orchestration.approval_service import WorkflowApprovalService
from src.orchestration.models import WorkflowRun, WorkflowStatus
from src.orchestration.workflow_repository import WorkflowRepository

PROJECT_ROOT = Path(__file__).resolve().parents[1]


DEMO_ROOT = PROJECT_ROOT / "data" / "demo"
LATEST_MANIFEST = DEMO_ROOT / "latest_run.json"


def load_settings():
    settings = Settings.from_env()

    if settings.app_env != "local":
        raise RuntimeError("This demonstration is local-only. Set APP_ENV=local before running.")

    return settings


def build_services(run_dir: Path):
    """Build repositories and recovery services isolated to one demo run."""
    settings = load_settings()

    workspace = run_dir / "workspace"
    repository_dir = run_dir / "repositories"
    repository_dir.mkdir(parents=True, exist_ok=True)

    repair_repository = RepairRepository(repository_path=repository_dir / "repairs.json")
    workflow_repository = WorkflowRepository(repository_path=repository_dir / "workflows.json")

    recovery_service = RepairRecoveryService(
        project_root=workspace,
        repository=repair_repository,
        settings=settings,
        output_dir=run_dir / "repair_reports",
    )

    # Keep backups and repair audit records inside this unique demo run.
    recovery_service.engine.backup_dir = run_dir / "backups"
    recovery_service.engine.audit_file = run_dir / "repair_audit.jsonl"

    approval_service = WorkflowApprovalService(
        project_root=workspace,
        workflow_repository=workflow_repository,
        repair_repository=repair_repository,
        recovery_service=recovery_service,
        settings=settings,
    )

    return (
        repair_repository,
        workflow_repository,
        recovery_service,
        approval_service,
    )


def read_latest_manifest():
    if not LATEST_MANIFEST.exists():
        raise FileNotFoundError("No demo run exists. Run the prepare command first.")

    manifest = json.loads(LATEST_MANIFEST.read_text(encoding="utf-8"))

    run_dir = (PROJECT_ROOT / manifest["run_dir"]).resolve()

    if not run_dir.is_relative_to(DEMO_ROOT.resolve()):
        raise ValueError("Demo manifest points outside the permitted demo directory.")

    if not run_dir.is_dir():
        raise FileNotFoundError(f"Demo run directory does not exist: {run_dir}")

    return manifest, run_dir


def prepare_demo():
    """Create a synthetic repair, validate it, and await human approval."""
    load_settings()

    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    run_id = f"{timestamp}_{uuid4().hex[:8]}"
    run_dir = DEMO_ROOT / "runs" / run_id

    if run_dir.exists():
        raise FileExistsError(f"Refusing to reuse existing demo directory: {run_dir}")

    workspace = run_dir / "workspace"
    source_dir = workspace / "src"
    test_dir = workspace / "tests"
    patch_dir = workspace / "patches"

    source_dir.mkdir(parents=True)
    test_dir.mkdir(parents=True)
    patch_dir.mkdir(parents=True)

    # This synthetic project is separate from the actual banking pipeline.
    (source_dir / "__init__.py").write_text("", encoding="utf-8")

    original_source = '''"""Synthetic fee calculation for the recovery demonstration."""


def calculate_fee(amount: float) -> float:
    """Calculate the transaction fee using the current configured rate."""
    return round(amount * 0.10, 2)
'''

    corrected_source = '''"""Synthetic fee calculation for the recovery demonstration."""


def calculate_fee(amount: float) -> float:
    """Calculate the transaction fee using the documented five percent rate."""
    return round(amount * 0.05, 2)
'''

    test_source = '''"""Tests for the isolated synthetic fee calculation."""

from src.demo_fee import calculate_fee


def test_fee_for_one_hundred():
    assert calculate_fee(100.00) == 5.00


def test_fee_for_two_hundred():
    assert calculate_fee(200.00) == 10.00


def test_fee_for_zero():
    assert calculate_fee(0.00) == 0.00
'''

    (source_dir / "demo_fee.py").write_text(original_source, encoding="utf-8")
    (test_dir / "test_demo_fee.py").write_text(test_source, encoding="utf-8")

    patch_file = patch_dir / "corrected_demo_fee.py"
    patch_file.write_text(corrected_source, encoding="utf-8")

    (
        repair_repository,
        workflow_repository,
        recovery_service,
        _,
    ) = build_services(run_dir)

    incident_id = f"INC-DEMO-{uuid4().hex[:10].upper()}"

    proposal = RepairProposal(
        incident_id=incident_id,
        rule_id="DEMO-FEE-001",
        dataset_name="synthetic_demo",
        repair_type="LOGIC_CORRECTION",
        title="Correct synthetic transaction fee calculation",
        root_cause=(
            "The demonstration source calculates a 10% fee, "
            "while the documented synthetic business rule requires 5%."
        ),
        proposed_change="Replace the 10% multiplier with a 5% multiplier.",
        target_files=["src/demo_fee.py"],
        risk_level="LOW",
        rationale=(
            "The isolated demonstration uses a deterministic fee rule. "
            "The replacement is validated and tested before completion."
        ),
        manual_review_steps=[
            "Review the documented five percent fee requirement.",
            "Inspect the proposed source replacement.",
            "Confirm the target is inside the isolated demo workspace.",
        ],
        prohibited_actions=[
            "Do not modify files outside the demo workspace.",
            "Do not access real banking data.",
            "Do not approve or execute unrelated repair proposals.",
        ],
        evidence={
            "expected_fee_rate": 0.05,
            "current_fee_rate": 0.10,
            "demonstration_only": True,
        },
    )

    repair_repository.save(proposal)

    # Static validation only: this does not apply the source replacement.
    validated_proposal = recovery_service.validate_patch(
        repair_id=proposal.repair_id,
        target_file="src/demo_fee.py",
        patch_file=patch_file,
    )

    if validated_proposal.status != RepairStatus.VALIDATED:
        validation_errors = (
            validated_proposal.validation.errors if validated_proposal.validation else []
        )
        raise RuntimeError(
            "Repair validation failed. "
            f"Status: {validated_proposal.status.value}; "
            f"errors: {validation_errors}"
        )

    workflow = WorkflowRun(
        batch_id=f"BATCH-DEMO-{run_id}",
        incident_ids=[incident_id],
        repair_ids=[proposal.repair_id],
        current_stage="DEMO_PREPARED",
        stage_results={
            "demonstration": {
                "type": "isolated_synthetic_recovery",
                "automatic_approval": False,
                "source_modified": False,
                "validation_status": "PASSED",
            }
        },
    )

    workflow.transition(WorkflowStatus.RUNNING)
    workflow.current_stage = "WAITING_FOR_APPROVAL"
    workflow.transition(WorkflowStatus.WAITING_FOR_APPROVAL)

    workflow_repository.save(workflow)

    manifest = {
        "run_id": run_id,
        "run_dir": str(run_dir.relative_to(PROJECT_ROOT)),
        "workflow_id": workflow.workflow_id,
        "repair_id": proposal.repair_id,
        "incident_id": incident_id,
        "created_at": datetime.now(UTC).isoformat(),
    }

    DEMO_ROOT.mkdir(parents=True, exist_ok=True)
    LATEST_MANIFEST.write_text(
        json.dumps(manifest, indent=2),
        encoding="utf-8",
    )
    (run_dir / "run_manifest.json").write_text(
        json.dumps(manifest, indent=2),
        encoding="utf-8",
    )

    print("\nLOCAL RECOVERY DEMO PREPARED")
    print("----------------------------------------")
    print(f"Run ID:          {run_id}")
    print(f"Workflow ID:     {workflow.workflow_id}")
    print(f"Incident ID:     {incident_id}")
    print(f"Repair ID:       {proposal.repair_id}")
    print(f"Workflow status: {workflow.status.value}")
    print(f"Repair status:   {validated_proposal.status.value}")
    print("Validation:      PASSED")
    print("Source modified: NO")
    print("Approval:        REQUIRED")
    print(f"Workspace:       {workspace}")
    print("\nNext: inspect the proposal, then explicitly approve it.")


def show_status():
    manifest, run_dir = read_latest_manifest()

    repair_repository, workflow_repository, _, _ = build_services(run_dir)

    workflow = workflow_repository.get(manifest["workflow_id"])
    repair = repair_repository.get(manifest["repair_id"])

    if workflow is None or repair is None:
        raise RuntimeError("Demo workflow or repair record is missing.")

    print("\nLOCAL RECOVERY DEMO STATUS")
    print("----------------------------------------")
    print(f"Run ID:          {manifest['run_id']}")
    print(f"Workflow ID:     {manifest['workflow_id']}")
    print(f"Repair ID:       {manifest['repair_id']}")
    print(f"Workflow status: {workflow['status']}")
    print(f"Repair status:   {repair['status']}")
    print(f"Target file:     {repair.get('validated_target_file')}")
    print(f"Approved by:     {repair.get('approved_by')}")
    print(f"Applied by:      {repair.get('applied_by')}")

    verification = repair.get("verification")

    if verification:
        print(f"Verification:    {verification.get('status')}")
        print(f"Tests passed:    {verification.get('passed_count')}")
        print(f"Tests failed:    {verification.get('failed_count')}")
        print(f"Rollback tried:  {verification.get('rollback_attempted')}")
        print(f"Rollback passed: {verification.get('rollback_succeeded')}")


def approve_demo(actor: str, reason: str):
    manifest, run_dir = read_latest_manifest()

    repair_repository, _, _, approval_service = build_services(run_dir)

    proposal = repair_repository.get(manifest["repair_id"])

    if proposal is None:
        raise RuntimeError("Demo repair proposal was not found.")

    if proposal["status"] != RepairStatus.VALIDATED.value:
        raise RuntimeError(
            f"Only a VALIDATED proposal can be approved. Current status: {proposal['status']}"
        )

    approval_service.approve_proposal(
        workflow_id=manifest["workflow_id"],
        repair_id=manifest["repair_id"],
        actor=actor,
        reason=reason,
    )

    updated = repair_repository.get(manifest["repair_id"])

    print("\nDEMO REPAIR APPROVED")
    print("----------------------------------------")
    print(f"Repair ID: {manifest['repair_id']}")
    print(f"Status:    {updated['status']}")
    print(f"Approved:  {updated.get('approved_by')}")
    print("Source modified: NO")
    print("\nApproval authorizes a separate execution step.")
    print("Run the execute command only after reviewing the approval.")


def execute_demo(actor: str):
    manifest, run_dir = read_latest_manifest()

    repair_repository, _, _, approval_service = build_services(run_dir)

    proposal = repair_repository.get(manifest["repair_id"])

    if proposal is None:
        raise RuntimeError("Demo repair proposal was not found.")

    if proposal["status"] != RepairStatus.APPROVED.value:
        raise RuntimeError("Execution is blocked. The proposal must be explicitly approved first.")

    workflow = approval_service.execute_approved_repairs(
        workflow_id=manifest["workflow_id"],
        actor=actor,
        test_paths=["tests"],
    )

    updated = repair_repository.get(manifest["repair_id"])

    print("\nDEMO EXECUTION FINISHED")
    print("----------------------------------------")
    print(f"Workflow status: {workflow.status.value}")
    print(f"Repair status:   {updated['status']}")

    verification = updated.get("verification")

    if verification:
        print(f"Verification:    {verification.get('status')}")
        print(f"Tests passed:    {verification.get('passed_count')}")
        print(f"Tests failed:    {verification.get('failed_count')}")
        print(f"Rollback tried:  {verification.get('rollback_attempted')}")
        print(f"Rollback passed: {verification.get('rollback_succeeded')}")

    print(f"Workspace:       {run_dir / 'workspace'}")
    print(f"Repair audit:    {run_dir / 'repair_audit.jsonl'}")


def main():
    parser = argparse.ArgumentParser(description="Isolated local banking recovery demonstration.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser(
        "prepare",
        help="Create and validate a new isolated synthetic repair.",
    )
    subparsers.add_parser(
        "status",
        help="Show the latest demo workflow and repair status.",
    )

    approve_parser = subparsers.add_parser(
        "approve",
        help="Explicitly approve the validated demo repair.",
    )
    approve_parser.add_argument("--actor", required=True)
    approve_parser.add_argument("--reason", required=True)

    execute_parser = subparsers.add_parser(
        "execute",
        help="Apply the approved repair and run isolated pytest verification.",
    )
    execute_parser.add_argument("--actor", required=True)

    args = parser.parse_args()

    if args.command == "prepare":
        prepare_demo()
    elif args.command == "status":
        show_status()
    elif args.command == "approve":
        approve_demo(args.actor, args.reason)
    elif args.command == "execute":
        execute_demo(args.actor)


if __name__ == "__main__":
    main()
