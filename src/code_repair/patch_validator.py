"""Validate proposed Python patches without modifying project source files."""

import ast
import subprocess
import tempfile
from pathlib import Path

from src.code_repair.models import RepairValidation


class PatchValidator:
    """Perform static validation of proposed Python source code."""

    MAX_PATCH_SIZE = 500_000
    RUFF_RULES = "E,F,W,I,B,UP"

    def __init__(self, project_root: Path | str | None = None) -> None:
        self.project_root = (
            Path(project_root).resolve() if project_root is not None else Path.cwd().resolve()
        )

    def _validate_target_path(self, target_file: str) -> str:
        """Reject paths outside the project and unsafe targets."""
        relative_path = Path(target_file)

        if relative_path.is_absolute():
            raise ValueError("Absolute target paths are not allowed.")

        if relative_path.suffix != ".py":
            raise ValueError("Only Python source files can be validated.")

        if ".." in relative_path.parts:
            raise ValueError("Path traversal is not allowed.")

        resolved_path = (self.project_root / relative_path).resolve()

        if not resolved_path.is_relative_to(self.project_root):
            raise ValueError("Target path must remain inside the project.")

        if resolved_path.is_symlink():
            raise ValueError("Symbolic link targets are not allowed.")

        return relative_path.as_posix()

    def validate_patch(
        self,
        target_file: str,
        proposed_content: str,
    ) -> RepairValidation:
        """Validate proposed Python content in a temporary workspace."""
        checks: list[str] = []
        errors: list[str] = []
        command_results: dict[str, object] = {}

        try:
            safe_target = self._validate_target_path(target_file)
        except ValueError as exc:
            return RepairValidation(
                passed=False,
                errors=[str(exc)],
                checks=checks,
            )

        if not isinstance(proposed_content, str):
            return RepairValidation(
                passed=False,
                errors=["Proposed content must be a string."],
                checks=checks,
            )

        if not proposed_content.strip():
            return RepairValidation(
                passed=False,
                errors=["Proposed content cannot be empty."],
                checks=checks,
            )

        if len(proposed_content.encode("utf-8")) > self.MAX_PATCH_SIZE:
            return RepairValidation(
                passed=False,
                errors=["Proposed patch exceeds the maximum size limit."],
                checks=checks,
            )

        try:
            ast.parse(proposed_content, filename=safe_target)
            checks.append("python_syntax")
        except SyntaxError as exc:
            return RepairValidation(
                passed=False,
                checks=checks,
                errors=[f"Python syntax error at line {exc.lineno}: {exc.msg}"],
            )

        with tempfile.TemporaryDirectory(prefix="banking_patch_validation_") as temp:
            temporary_file = Path(temp) / Path(safe_target).name
            temporary_file.write_text(proposed_content, encoding="utf-8")

            command = [
                "ruff",
                "check",
                "--isolated",
                "--select",
                self.RUFF_RULES,
                "--line-length",
                "100",
                "--output-format",
                "concise",
                str(temporary_file),
            ]

            try:
                result = subprocess.run(
                    command,
                    capture_output=True,
                    text=True,
                    timeout=30,
                    check=False,
                )

                command_results["ruff"] = {
                    "returncode": result.returncode,
                    "stdout": result.stdout,
                    "stderr": result.stderr,
                }

                if result.returncode == 0:
                    checks.append("ruff_static_analysis")
                else:
                    errors.append(
                        result.stdout.strip()
                        or result.stderr.strip()
                        or "Ruff static analysis failed."
                    )

            except (subprocess.TimeoutExpired, FileNotFoundError) as exc:
                errors.append(f"Ruff validation could not complete: {exc}")

        return RepairValidation(
            passed=not errors,
            checks=checks,
            errors=errors,
            command_results=command_results,
        )
