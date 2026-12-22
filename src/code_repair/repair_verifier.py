"""Run controlled automated tests after applying a repair."""

import json
import re
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.code_repair.models import RepairProposal, RepairStatus, RepairVerification
from src.code_repair.repair_engine import RepairEngine


class RepairVerifier:
    """Verify applied repairs and request rollback when verification fails."""

    MAX_OUTPUT_LENGTH = 20_000

    def __init__(
        self,
        project_root: Path | str,
        timeout_seconds: int = 300,
        test_paths: list[str] | None = None,
        audit_file: Path | str | None = None,
    ) -> None:
        if timeout_seconds <= 0:
            raise ValueError("Verification timeout must be greater than zero.")

        self.project_root = Path(project_root).resolve()
        self.timeout_seconds = timeout_seconds
        self.test_paths = test_paths or ["tests"]

        self.audit_file = (
            Path(audit_file)
            if audit_file is not None
            else self.project_root / "data" / "recovery" / "repairs" / "verification_audit.jsonl"
        )

        self._validate_test_paths()

    def _validate_test_paths(self) -> None:
        """Ensure every configured test path exists inside the project."""
        if not self.test_paths:
            raise ValueError("At least one test path must be configured.")

        for test_path in self.test_paths:
            path = Path(test_path)

            if path.is_absolute() or ".." in path.parts:
                raise ValueError("Test paths must be safe project-relative paths.")

            resolved = (self.project_root / path).resolve()

            if not resolved.is_relative_to(self.project_root):
                raise ValueError("Test paths must remain inside the project.")

            if not resolved.exists():
                raise FileNotFoundError(f"Configured test path does not exist: {test_path}")

    def _write_audit_event(self, event: dict[str, Any]) -> None:
        """Append a verification event to the audit log."""
        self.audit_file.parent.mkdir(parents=True, exist_ok=True)

        with self.audit_file.open("a", encoding="utf-8") as file:
            file.write(json.dumps(event, ensure_ascii=False, allow_nan=False) + "\n")
            file.flush()

    @staticmethod
    def _extract_test_counts(output: str) -> tuple[int, int]:
        """Extract pytest passed and failed counts from its terminal summary."""
        passed_matches = re.findall(r"(\d+) passed", output)
        failed_matches = re.findall(r"(\d+) failed", output)

        passed_count = int(passed_matches[-1]) if passed_matches else 0
        failed_count = int(failed_matches[-1]) if failed_matches else 0

        return passed_count, failed_count

    def _persist_result(
        self,
        proposal: RepairProposal,
        verification: RepairVerification,
        event_name: str,
    ) -> None:
        """Persist verification data and append its audit event."""
        proposal.verification = verification

        if event_name == "REPAIR_VERIFICATION_COMPLETED":
            proposal_event = {
                "event": event_name,
                "repair_id": proposal.repair_id,
                "incident_id": proposal.incident_id,
                "verification_status": verification.status,
                "exit_code": verification.exit_code,
                "passed_count": verification.passed_count,
                "failed_count": verification.failed_count,
                "duration_seconds": verification.duration_seconds,
                "timestamp": verification.completed_at,
            }
        else:
            proposal_event = {
                "event": event_name,
                "repair_id": proposal.repair_id,
                "incident_id": proposal.incident_id,
                "rollback_attempted": verification.rollback_attempted,
                "rollback_succeeded": verification.rollback_succeeded,
                "rollback_error": verification.rollback_error,
                "timestamp": verification.completed_at,
            }

        proposal_event["source_code_executed"] = False
        proposal_event["test_code_executed"] = True

        self._write_audit_event(proposal_event)
        self._repository_save(proposal)

    @staticmethod
    def _repository_save(proposal: RepairProposal) -> None:
        """Persist the proposal through its associated repository.

        The verifier receives the engine separately, so repository persistence
        is performed by verify_applied_repair after this result is assigned.
        """
        return None

    def verify_applied_repair(
        self,
        proposal: RepairProposal,
        engine: RepairEngine,
        actor: str,
    ) -> RepairVerification:
        """Run pytest and automatically request rollback when verification fails."""
        if proposal.status != RepairStatus.APPLIED:
            raise ValueError("Only APPLIED repairs can be verified.")

        if not isinstance(actor, str) or not actor.strip():
            raise ValueError("Verification actor is required.")

        if proposal.verification is not None:
            raise ValueError("This repair already has a verification result.")

        command = [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            *self.test_paths,
        ]

        started_at = datetime.now(UTC).isoformat()
        start_time = time.monotonic()

        exit_code: int | None = None
        stdout = ""
        stderr = ""
        timed_out = False
        status = "ERROR"

        try:
            result = subprocess.run(
                command,
                cwd=self.project_root,
                capture_output=True,
                text=True,
                timeout=self.timeout_seconds,
                check=False,
                shell=False,
            )

            exit_code = result.returncode
            stdout = result.stdout
            stderr = result.stderr
            status = "PASSED" if exit_code == 0 else "FAILED"

        except subprocess.TimeoutExpired as error:
            timed_out = True
            status = "TIMEOUT"
            stdout = error.stdout or ""
            stderr = error.stderr or ""

            if isinstance(stdout, bytes):
                stdout = stdout.decode("utf-8", errors="replace")

            if isinstance(stderr, bytes):
                stderr = stderr.decode("utf-8", errors="replace")

            stderr += "\nVerification exceeded its configured timeout."

        except OSError as error:
            status = "ERROR"
            stderr = str(error)

        duration = time.monotonic() - start_time
        completed_at = datetime.now(UTC).isoformat()

        combined_output = f"{stdout}\n{stderr}"
        passed_count, failed_count = self._extract_test_counts(combined_output)

        verification = RepairVerification(
            status=status,
            command=command,
            test_paths=list(self.test_paths),
            exit_code=exit_code,
            passed_count=passed_count,
            failed_count=failed_count,
            duration_seconds=round(duration, 3),
            stdout=stdout[-self.MAX_OUTPUT_LENGTH :],
            stderr=stderr[-self.MAX_OUTPUT_LENGTH :],
            started_at=started_at,
            completed_at=completed_at,
            timed_out=timed_out,
        )

        proposal.verification = verification

        self._write_audit_event(
            {
                "event": "REPAIR_VERIFICATION_COMPLETED",
                "repair_id": proposal.repair_id,
                "incident_id": proposal.incident_id,
                "verification_status": verification.status,
                "exit_code": verification.exit_code,
                "passed_count": verification.passed_count,
                "failed_count": verification.failed_count,
                "duration_seconds": verification.duration_seconds,
                "timestamp": verification.completed_at,
                "source_code_executed": False,
                "test_code_executed": True,
            }
        )

        engine.repository.save(proposal)

        if status != "PASSED":
            verification.rollback_attempted = True

            try:
                engine.rollback(
                    proposal=proposal,
                    actor=actor,
                    reason=(
                        f"Automated post-repair verification {status.lower()}. "
                        f"Exit code: {exit_code}."
                    ),
                )

                verification.rollback_succeeded = True

            except Exception as error:
                verification.rollback_error = str(error)

            proposal.verification = verification
            engine.repository.save(proposal)

            self._write_audit_event(
                {
                    "event": "REPAIR_VERIFICATION_ROLLBACK",
                    "repair_id": proposal.repair_id,
                    "incident_id": proposal.incident_id,
                    "rollback_attempted": verification.rollback_attempted,
                    "rollback_succeeded": verification.rollback_succeeded,
                    "rollback_error": verification.rollback_error,
                    "timestamp": datetime.now(UTC).isoformat(),
                    "source_code_executed": False,
                    "test_code_executed": True,
                }
            )

        return verification
