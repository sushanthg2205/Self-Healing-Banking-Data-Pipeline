"""Generate and validate controlled repair proposals."""

import json
from pathlib import Path
from typing import Any

from config.settings import RECOVERY_DATA_DIR
from src.code_repair.models import RepairProposal, RepairStatus
from src.code_repair.patch_validator import PatchValidator
from src.code_repair.repair_catalog import get_repair_knowledge
from src.code_repair.repair_repository import RepairRepository


class RepairProposalGenerator:
    """Generate, validate, and persist controlled repair proposals."""

    def __init__(
        self,
        output_dir: Path | str | None = None,
        project_root: Path | str | None = None,
        repository: RepairRepository | None = None,
    ) -> None:
        self.output_dir = (
            Path(output_dir) if output_dir is not None else RECOVERY_DATA_DIR / "repairs"
        )
        self.output_dir.mkdir(parents=True, exist_ok=True)

        self.project_root = (
            Path(project_root).resolve() if project_root is not None else Path.cwd().resolve()
        )

        self.validator = PatchValidator(self.project_root)

        self.repository = repository or RepairRepository(
            repository_path=self.output_dir / "repair_repository.json"
        )

    def _persist_proposal(self, proposal: RepairProposal) -> None:
        """Save the latest proposal state in the persistent repository."""
        self.repository.save(proposal)

    @staticmethod
    def _validate_investigation(investigation: dict[str, Any]) -> None:
        """Validate the minimum investigation fields."""
        required = {
            "incident_id",
            "dataset_name",
            "rule_id",
            "root_cause",
            "explanation",
            "evidence",
        }

        missing = required - investigation.keys()

        if missing:
            raise ValueError(f"Investigation is missing required fields: {sorted(missing)}")

        if not investigation["incident_id"]:
            raise ValueError("Investigation incident_id cannot be empty.")

        if not investigation["rule_id"]:
            raise ValueError("Investigation rule_id cannot be empty.")

        if not isinstance(investigation["evidence"], dict):
            raise ValueError("Investigation evidence must be a dictionary.")

    def generate_proposal(
        self,
        investigation: dict[str, Any],
    ) -> RepairProposal:
        """Generate and persist one draft repair proposal."""
        self._validate_investigation(investigation)
        knowledge = get_repair_knowledge(str(investigation["rule_id"]))

        proposal = RepairProposal(
            incident_id=str(investigation["incident_id"]),
            rule_id=str(investigation["rule_id"]),
            dataset_name=str(investigation["dataset_name"]),
            repair_type=knowledge["repair_type"],
            title=knowledge["title"],
            root_cause=str(investigation["root_cause"]),
            proposed_change=knowledge["proposed_change"],
            target_files=list(knowledge["target_files"]),
            risk_level=knowledge["risk_level"],
            rationale=knowledge["rationale"],
            manual_review_steps=list(knowledge["manual_review_steps"]),
            prohibited_actions=list(knowledge["prohibited_actions"]),
            evidence=dict(investigation["evidence"]),
        )

        self._persist_proposal(proposal)
        return proposal

    def generate_many(
        self,
        investigations: list[dict[str, Any]],
    ) -> list[RepairProposal]:
        """Generate and persist proposals for multiple investigations."""
        return [self.generate_proposal(investigation) for investigation in investigations]

    def validate_proposal(
        self,
        proposal: RepairProposal,
        target_file: str,
        proposed_content: str,
    ) -> RepairProposal:
        """Validate supplied code without modifying the original project."""
        normalized_target = Path(target_file).as_posix()

        approved_targets = {Path(path).as_posix() for path in proposal.target_files}

        if normalized_target not in approved_targets:
            raise ValueError(
                f"Target file is not approved for rule {proposal.rule_id}: {target_file}"
            )

        proposal.code_patch = proposed_content
        proposal.validated_target_file = normalized_target

        validation = self.validator.validate_patch(
            target_file=normalized_target,
            proposed_content=proposed_content,
        )

        proposal.validation = validation

        if validation.passed:
            proposal.status = RepairStatus.VALIDATED
        else:
            proposal.status = RepairStatus.REJECTED

        self._persist_proposal(proposal)
        return proposal

    def validate_supplied_patches(
        self,
        proposals: list[RepairProposal],
        patches: dict[str, dict[str, str]],
    ) -> list[RepairProposal]:
        """Validate patches supplied by repair ID.

        Each patch entry must contain:
            target_file: approved project-relative Python path
            content: complete proposed Python file content
        """
        for proposal in proposals:
            patch = patches.get(proposal.repair_id)

            if patch is None:
                continue

            if not isinstance(patch, dict):
                raise ValueError(f"Patch for {proposal.repair_id} must be a dictionary.")

            target_file = patch.get("target_file")
            content = patch.get("content")

            if not isinstance(target_file, str) or not target_file:
                raise ValueError(f"Patch for {proposal.repair_id} has no valid target_file.")

            if not isinstance(content, str):
                raise ValueError(f"Patch for {proposal.repair_id} has no valid content.")

            self.validate_proposal(
                proposal=proposal,
                target_file=target_file,
                proposed_content=content,
            )

        return proposals

    def write_proposals(
        self,
        proposals: list[RepairProposal],
        source_report: str,
    ) -> Path:
        """Persist generated proposals and validation results as a JSON report."""
        report = {
            "source_investigation_report": source_report,
            "total_proposals": len(proposals),
            "approval_required": True,
            "source_files_modified": False,
            "source_code_executed": False,
            "validation_summary": {
                "validated": sum(
                    proposal.status == RepairStatus.VALIDATED for proposal in proposals
                ),
                "rejected": sum(proposal.status == RepairStatus.REJECTED for proposal in proposals),
                "draft": sum(proposal.status == RepairStatus.DRAFT for proposal in proposals),
            },
            "proposals": [proposal.to_dict() for proposal in proposals],
        }

        output_path = self.output_dir / f"{Path(source_report).stem}_repairs.json"
        temporary_path = output_path.with_suffix(".json.tmp")

        try:
            temporary_path.write_text(
                json.dumps(
                    report,
                    indent=2,
                    ensure_ascii=False,
                    allow_nan=False,
                ),
                encoding="utf-8",
            )
            temporary_path.replace(output_path)
        finally:
            temporary_path.unlink(missing_ok=True)

        return output_path

    def generate_from_report(
        self,
        report_path: Path | str,
        patches: dict[str, dict[str, str]] | None = None,
    ) -> tuple[list[RepairProposal], Path]:
        """Load an investigation report and generate repair proposals."""
        report_path = Path(report_path)

        if not report_path.is_file():
            raise FileNotFoundError(f"Investigation report not found: {report_path}")

        report = json.loads(report_path.read_text(encoding="utf-8"))

        if not isinstance(report, dict):
            raise ValueError("Investigation report must contain a JSON object.")

        investigations = report.get("investigations")

        if not isinstance(investigations, list):
            raise ValueError("Investigation report must contain an investigations list.")

        if not investigations:
            raise ValueError("Investigation report contains no investigations.")

        if not all(isinstance(item, dict) for item in investigations):
            raise ValueError("Every investigation must be a JSON object.")

        proposals = self.generate_many(investigations)

        if patches:
            self.validate_supplied_patches(proposals, patches)

        output_path = self.write_proposals(proposals, report_path.name)

        return proposals, output_path
