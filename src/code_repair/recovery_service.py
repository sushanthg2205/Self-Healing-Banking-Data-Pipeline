"""Coordinate the approval-gated banking repair lifecycle."""

from dataclasses import fields
from pathlib import Path
from typing import Any

from config.settings import RECOVERY_DATA_DIR, Settings
from src.code_repair.models import (
    RepairProposal,
    RepairStatus,
    RepairValidation,
    RepairVerification,
)
from src.code_repair.patch_generator import RepairProposalGenerator
from src.code_repair.repair_engine import RepairEngine
from src.code_repair.repair_repository import RepairRepository
from src.code_repair.repair_repository_factory import create_repair_repository
from src.code_repair.repair_verifier import RepairVerifier


class RepairRecoveryService:
    """Load, validate, and coordinate controlled repair proposals."""

    REQUIRED_PROPOSAL_FIELDS = {
        "incident_id",
        "rule_id",
        "dataset_name",
        "repair_type",
        "title",
        "root_cause",
        "proposed_change",
        "target_files",
        "risk_level",
        "rationale",
    }

    def __init__(
        self,
        project_root: Path | str | None = None,
        repository: RepairRepository | None = None,
        timeout_seconds: int = 300,
        settings: Settings | None = None,
        output_dir: Path | str | None = None,
    ) -> None:
        self.settings = settings or Settings.from_env()

        self.project_root = (
            Path(project_root).resolve() if project_root is not None else Path.cwd().resolve()
        )

        if timeout_seconds <= 0:
            raise ValueError("Verification timeout must be greater than zero.")

        self.timeout_seconds = timeout_seconds

        # Use the configured local JSON or AWS DynamoDB/S3 repository.
        self.repository = (
            repository
            if repository is not None
            else create_repair_repository(settings=self.settings)
        )

        # Reports are separate from repository persistence.
        if output_dir is not None:
            resolved_output_dir = Path(output_dir)
        elif self.settings.app_env == "aws":
            resolved_output_dir = Path("/tmp/banking-repair-reports")
        else:
            resolved_output_dir = RECOVERY_DATA_DIR / "repairs"

        resolved_output_dir.mkdir(parents=True, exist_ok=True)
        self.output_dir = resolved_output_dir

        self.generator = RepairProposalGenerator(
            output_dir=self.output_dir,
            project_root=self.project_root,
            repository=self.repository,
        )

        self.engine = RepairEngine(
            project_root=self.project_root,
            repository=self.repository,
        )

    def _require_local_engine(self, operation: str) -> None:
        """Prevent local filesystem repair operations in AWS mode."""
        if self.settings.app_env == "aws":
            raise RuntimeError(
                f"{operation} is disabled in AWS mode. "
                "Use the controlled AWS recovery and CI/CD workflow instead."
            )

    @staticmethod
    def _deserialize_proposal(record: dict[str, Any]) -> RepairProposal:
        """Reconstruct a proposal and its nested models from repository JSON."""
        if not isinstance(record, dict):
            raise ValueError("Stored repair proposal must be a dictionary.")

        missing = RepairRecoveryService.REQUIRED_PROPOSAL_FIELDS - record.keys()

        if missing:
            raise ValueError(f"Stored proposal is missing required fields: {sorted(missing)}")

        proposal_fields = {item.name for item in fields(RepairProposal)}
        payload = {key: value for key, value in record.items() if key in proposal_fields}

        try:
            payload["status"] = RepairStatus(payload.get("status", "DRAFT"))

            validation = payload.get("validation")
            if validation is not None:
                if not isinstance(validation, dict):
                    raise ValueError("Stored validation must be a dictionary.")
                payload["validation"] = RepairValidation(**validation)

            verification = payload.get("verification")
            if verification is not None:
                if not isinstance(verification, dict):
                    raise ValueError("Stored verification must be a dictionary.")
                payload["verification"] = RepairVerification(**verification)

            return RepairProposal(**payload)

        except (TypeError, ValueError) as exc:
            raise ValueError(
                f"Unable to reconstruct proposal {record.get('repair_id', '<unknown>')}: {exc}"
            ) from exc

    def get_proposal(self, repair_id: str) -> RepairProposal:
        """Load one proposal from persistent storage."""
        record = self.repository.get(repair_id)

        if record is None:
            raise KeyError(f"Repair proposal not found: {repair_id}")

        return self._deserialize_proposal(record)

    def list_proposals(
        self,
        status: str | None = None,
        incident_id: str | None = None,
    ) -> list[RepairProposal]:
        """List stored proposals with optional filters."""
        if status is not None:
            status = RepairStatus(status).value

        records = self.repository.list_all(
            status=status,
            incident_id=incident_id,
        )

        return [self._deserialize_proposal(record) for record in records]

    def validate_patch(
        self,
        repair_id: str,
        target_file: str,
        patch_file: Path | str,
    ) -> RepairProposal:
        """Validate complete proposed Python source from an external file."""
        proposal = self.get_proposal(repair_id)

        allowed_statuses = {
            RepairStatus.DRAFT,
            RepairStatus.REJECTED,
            RepairStatus.VALIDATED,
        }

        if proposal.status not in allowed_statuses:
            raise ValueError(f"Cannot validate a proposal in {proposal.status.value} status.")

        source_path = Path(patch_file).expanduser()

        if not source_path.is_file():
            raise FileNotFoundError(f"Proposed patch file not found: {source_path}")

        try:
            proposed_content = source_path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            raise ValueError(f"Unable to read proposed patch as UTF-8: {exc}") from exc

        return self.generator.validate_proposal(
            proposal=proposal,
            target_file=target_file,
            proposed_content=proposed_content,
        )

    def approve(
        self,
        repair_id: str,
        actor: str,
        reason: str,
    ) -> RepairProposal:
        """Approve a successfully validated proposal in local mode."""
        self._require_local_engine("Repair approval")

        proposal = self.get_proposal(repair_id)

        return self.engine.approve(
            proposal=proposal,
            actor=actor,
            reason=reason,
        )

    def apply(
        self,
        repair_id: str,
        actor: str,
    ) -> RepairProposal:
        """Apply an approved repair in local mode."""
        self._require_local_engine("Repair application")

        proposal = self.get_proposal(repair_id)

        return self.engine.apply(
            proposal=proposal,
            actor=actor,
        )

    def verify(
        self,
        repair_id: str,
        actor: str,
        test_paths: list[str] | None = None,
    ) -> RepairVerification:
        """Run local post-repair tests and automatic rollback on failure."""
        self._require_local_engine("Local repair verification")

        proposal = self.get_proposal(repair_id)

        verifier = RepairVerifier(
            project_root=self.project_root,
            timeout_seconds=self.timeout_seconds,
            test_paths=(test_paths if test_paths is not None else ["tests"]),
        )

        return verifier.verify_applied_repair(
            proposal=proposal,
            engine=self.engine,
            actor=actor,
        )

    def rollback(
        self,
        repair_id: str,
        actor: str,
        reason: str,
    ) -> RepairProposal:
        """Manually roll back an applied repair in local mode."""
        self._require_local_engine("Repair rollback")

        proposal = self.get_proposal(repair_id)

        return self.engine.rollback(
            proposal=proposal,
            actor=actor,
            reason=reason,
        )
