"""Approval-gated repair application with backups and persistent audit records."""

import hashlib
import json
import os
import shutil
import stat
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from config.settings import RECOVERY_DATA_DIR
from src.code_repair.models import RepairProposal, RepairStatus
from src.code_repair.patch_validator import PatchValidator
from src.code_repair.repair_repository import RepairRepository


class RepairEngine:
    """Approve, apply, and roll back repairs with explicit authorization."""

    def __init__(
        self,
        project_root: Path | str | None = None,
        backup_dir: Path | str | None = None,
        audit_file: Path | str | None = None,
        repository: RepairRepository | None = None,
    ) -> None:
        self.project_root = (
            Path(project_root).resolve() if project_root is not None else Path.cwd().resolve()
        )

        recovery_root = RECOVERY_DATA_DIR / "repairs"

        self.backup_dir = Path(backup_dir) if backup_dir is not None else recovery_root / "backups"
        self.audit_file = (
            Path(audit_file) if audit_file is not None else recovery_root / "repair_audit.jsonl"
        )
        self.repository = repository or RepairRepository()

        self.validator = PatchValidator(self.project_root)

    @staticmethod
    def _sha256(content: bytes) -> str:
        """Return a SHA-256 digest for bytes."""
        return hashlib.sha256(content).hexdigest()

    def _resolve_target(self, target_file: str) -> Path:
        """Resolve an existing project file while rejecting unsafe paths."""
        relative_path = Path(target_file)

        if relative_path.is_absolute():
            raise ValueError("Absolute target paths are not allowed.")

        if ".." in relative_path.parts:
            raise ValueError("Path traversal is not allowed.")

        if relative_path.suffix != ".py":
            raise ValueError("Only Python source files can be modified.")

        candidate = self.project_root / relative_path

        current = candidate
        while current != self.project_root:
            if current.is_symlink():
                raise ValueError("Symbolic link targets are not allowed.")
            current = current.parent

        resolved = candidate.resolve()

        if not resolved.is_relative_to(self.project_root):
            raise ValueError("Target path must remain inside the project.")

        if not resolved.is_file():
            raise FileNotFoundError(f"Repair target does not exist: {target_file}")

        return resolved

    def _write_audit_event(self, event: dict[str, Any]) -> None:
        """Append one JSON audit event."""
        self.audit_file.parent.mkdir(parents=True, exist_ok=True)

        with self.audit_file.open("a", encoding="utf-8") as file:
            file.write(json.dumps(event, ensure_ascii=False, allow_nan=False) + "\n")
            file.flush()
            os.fsync(file.fileno())

    def _persist_proposal(self, proposal: RepairProposal) -> None:
        """Persist the latest successful lifecycle state."""
        self.repository.save(proposal)

    def _atomic_restore(self, target_path: Path, content: bytes) -> None:
        """Replace a target file atomically using supplied bytes."""
        temporary_path: Path | None = None

        try:
            with tempfile.NamedTemporaryFile(
                mode="wb",
                prefix=f".{target_path.name}.",
                suffix=".restore.tmp",
                dir=target_path.parent,
                delete=False,
            ) as temporary_file:
                temporary_file.write(content)
                temporary_file.flush()
                os.fsync(temporary_file.fileno())
                temporary_path = Path(temporary_file.name)

            os.chmod(temporary_path, stat.S_IMODE(target_path.stat().st_mode))
            os.replace(temporary_path, target_path)
            temporary_path = None

        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)

    def approve(
        self,
        proposal: RepairProposal,
        actor: str,
        reason: str,
    ) -> RepairProposal:
        """Approve a validated patch and persist its approval metadata."""
        if not isinstance(actor, str) or not actor.strip():
            raise ValueError("Approval actor is required.")

        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("Approval reason is required.")

        if proposal.status != RepairStatus.VALIDATED:
            raise ValueError("Only VALIDATED proposals can be approved.")

        if proposal.validation is None or not proposal.validation.passed:
            raise ValueError("A successful patch validation is required.")

        if not proposal.code_patch:
            raise ValueError("A validated code patch is required.")

        target_file = proposal.validated_target_file

        if not target_file:
            raise ValueError("The validated target file has not been recorded.")

        if target_file not in {Path(path).as_posix() for path in proposal.target_files}:
            raise ValueError("The validated target is not in the proposal's approved file list.")

        target_path = self._resolve_target(target_file)
        original_hash = self._sha256(target_path.read_bytes())
        patch_hash = self._sha256(proposal.code_patch.encode("utf-8"))
        approved_at = datetime.now(UTC).isoformat()

        proposal.approved_by = actor.strip()
        proposal.approval_reason = reason.strip()
        proposal.approved_at = approved_at
        proposal.original_sha256 = original_hash
        proposal.patch_sha256 = patch_hash
        proposal.status = RepairStatus.APPROVED

        self._write_audit_event(
            {
                "event": "REPAIR_APPROVED",
                "repair_id": proposal.repair_id,
                "incident_id": proposal.incident_id,
                "rule_id": proposal.rule_id,
                "target_file": target_file,
                "actor": proposal.approved_by,
                "reason": proposal.approval_reason,
                "original_sha256": original_hash,
                "patch_sha256": patch_hash,
                "timestamp": approved_at,
            }
        )

        self._persist_proposal(proposal)
        return proposal

    def apply(
        self,
        proposal: RepairProposal,
        actor: str,
    ) -> RepairProposal:
        """Apply an approved patch after verifying hashes and re-running checks."""
        if not isinstance(actor, str) or not actor.strip():
            raise ValueError("Application actor is required.")

        if proposal.status != RepairStatus.APPROVED:
            raise ValueError("Only APPROVED proposals can be applied.")

        target_file = proposal.validated_target_file

        if not target_file:
            raise ValueError("The approved target file is missing.")

        if not proposal.code_patch:
            raise ValueError("The approved code patch is missing.")

        if not proposal.original_sha256 or not proposal.patch_sha256:
            raise ValueError("Approval hash metadata is incomplete.")

        target_path = self._resolve_target(target_file)
        current_hash = self._sha256(target_path.read_bytes())

        if current_hash != proposal.original_sha256:
            raise RuntimeError(
                "Target file changed after approval. Revalidate and approve the repair again."
            )

        patch_bytes = proposal.code_patch.encode("utf-8")
        current_patch_hash = self._sha256(patch_bytes)

        if current_patch_hash != proposal.patch_sha256:
            raise RuntimeError(
                "Proposed patch changed after approval. Revalidate and approve it again."
            )

        validation = self.validator.validate_patch(target_file, proposal.code_patch)

        if not validation.passed:
            raise RuntimeError(f"Patch failed revalidation before application: {validation.errors}")

        self.backup_dir.mkdir(parents=True, exist_ok=True)
        backup_path = self.backup_dir / f"{proposal.repair_id}_{target_path.name}.bak"

        if backup_path.exists():
            raise FileExistsError(f"Repair backup already exists: {backup_path}")

        original_content = target_path.read_bytes()
        shutil.copy2(target_path, backup_path)

        temporary_path: Path | None = None

        try:
            with tempfile.NamedTemporaryFile(
                mode="wb",
                prefix=f".{target_path.name}.",
                suffix=".repair.tmp",
                dir=target_path.parent,
                delete=False,
            ) as temporary_file:
                temporary_file.write(patch_bytes)
                temporary_file.flush()
                os.fsync(temporary_file.fileno())
                temporary_path = Path(temporary_file.name)

            os.chmod(temporary_path, stat.S_IMODE(target_path.stat().st_mode))

            if self._sha256(target_path.read_bytes()) != proposal.original_sha256:
                raise RuntimeError("Target file changed during repair application.")

            os.replace(temporary_path, target_path)
            temporary_path = None

        except Exception:
            if (
                target_path.exists()
                and self._sha256(target_path.read_bytes()) != proposal.original_sha256
            ):
                self._atomic_restore(target_path, original_content)
            raise

        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)

        applied_hash = self._sha256(target_path.read_bytes())
        applied_at = datetime.now(UTC).isoformat()

        proposal.applied_by = actor.strip()
        proposal.applied_at = applied_at
        proposal.backup_file = str(backup_path)
        proposal.applied_sha256 = applied_hash
        proposal.status = RepairStatus.APPLIED

        self._write_audit_event(
            {
                "event": "REPAIR_APPLIED",
                "repair_id": proposal.repair_id,
                "incident_id": proposal.incident_id,
                "rule_id": proposal.rule_id,
                "target_file": target_file,
                "actor": proposal.applied_by,
                "backup_file": str(backup_path),
                "original_sha256": proposal.original_sha256,
                "applied_sha256": applied_hash,
                "timestamp": applied_at,
                "source_code_executed": False,
            }
        )

        self._persist_proposal(proposal)
        return proposal

    def rollback(
        self,
        proposal: RepairProposal,
        actor: str,
        reason: str,
    ) -> RepairProposal:
        """Restore the original file from its verified backup and persist rollback."""
        if not isinstance(actor, str) or not actor.strip():
            raise ValueError("Rollback actor is required.")

        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("Rollback reason is required.")

        if proposal.status != RepairStatus.APPLIED:
            raise ValueError("Only APPLIED repairs can be rolled back.")

        if not proposal.validated_target_file:
            raise ValueError("The applied target file is missing.")

        if not proposal.applied_sha256 or not proposal.original_sha256:
            raise ValueError("Applied repair hash metadata is incomplete.")

        target_path = self._resolve_target(proposal.validated_target_file)

        expected_backup = self.backup_dir / f"{proposal.repair_id}_{target_path.name}.bak"

        if not expected_backup.is_file():
            raise FileNotFoundError("The original repair backup cannot be found.")

        if proposal.backup_file != str(expected_backup):
            raise ValueError("Backup path does not match the recorded repair backup.")

        backup_content = expected_backup.read_bytes()

        if self._sha256(backup_content) != proposal.original_sha256:
            raise RuntimeError("Backup integrity check failed. Rollback was refused.")

        current_hash = self._sha256(target_path.read_bytes())

        if current_hash != proposal.applied_sha256:
            raise RuntimeError(
                "Target file changed after repair application. "
                "Rollback was refused to prevent overwriting newer changes."
            )

        self._atomic_restore(target_path, backup_content)

        restored_hash = self._sha256(target_path.read_bytes())

        if restored_hash != proposal.original_sha256:
            raise RuntimeError("Restored file hash does not match the original file.")

        rolled_back_at = datetime.now(UTC).isoformat()

        proposal.rolled_back_by = actor.strip()
        proposal.rolled_back_at = rolled_back_at
        proposal.status = RepairStatus.ROLLED_BACK

        self._write_audit_event(
            {
                "event": "REPAIR_ROLLED_BACK",
                "repair_id": proposal.repair_id,
                "incident_id": proposal.incident_id,
                "rule_id": proposal.rule_id,
                "target_file": proposal.validated_target_file,
                "actor": proposal.rolled_back_by,
                "reason": reason.strip(),
                "backup_file": str(expected_backup),
                "restored_sha256": restored_hash,
                "timestamp": rolled_back_at,
                "source_code_executed": False,
            }
        )

        self._persist_proposal(proposal)
        return proposal
