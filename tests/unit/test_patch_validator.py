"""Tests for controlled Python patch validation."""

from src.code_repair.patch_validator import PatchValidator

VALID_CODE = '''"""Example banking transformation."""

def calculate_balance(amount: float) -> float:
    return amount
'''


def test_valid_python_patch_passes_static_validation(tmp_path):
    validator = PatchValidator(tmp_path)

    result = validator.validate_patch(
        "src/example.py",
        VALID_CODE,
    )

    assert result.passed is True
    assert "python_syntax" in result.checks
    assert "ruff_static_analysis" in result.checks
    assert result.errors == []


def test_invalid_python_syntax_is_rejected(tmp_path):
    validator = PatchValidator(tmp_path)

    result = validator.validate_patch(
        "src/example.py",
        "def broken_function(:\n    pass",
    )

    assert result.passed is False
    assert any("syntax error" in error.lower() for error in result.errors)


def test_path_traversal_is_rejected(tmp_path):
    validator = PatchValidator(tmp_path)

    result = validator.validate_patch(
        "../outside.py",
        VALID_CODE,
    )

    assert result.passed is False
    assert any("traversal" in error.lower() for error in result.errors)


def test_absolute_path_is_rejected(tmp_path):
    validator = PatchValidator(tmp_path)

    result = validator.validate_patch(
        str(tmp_path / "outside.py"),
        VALID_CODE,
    )

    assert result.passed is False
    assert any("absolute" in error.lower() for error in result.errors)


def test_non_python_target_is_rejected(tmp_path):
    validator = PatchValidator(tmp_path)

    result = validator.validate_patch(
        "config/settings.yaml",
        "name: banking",
    )

    assert result.passed is False


def test_empty_patch_is_rejected(tmp_path):
    validator = PatchValidator(tmp_path)

    result = validator.validate_patch("src/example.py", "   ")

    assert result.passed is False


def test_original_project_file_is_not_modified(tmp_path):
    source_file = tmp_path / "src" / "example.py"
    source_file.parent.mkdir()
    source_file.write_text("original_value = 100\n", encoding="utf-8")

    validator = PatchValidator(tmp_path)

    result = validator.validate_patch(
        "src/example.py",
        "proposed_value = 200\n",
    )

    assert result.passed is True
    assert source_file.read_text(encoding="utf-8") == "original_value = 100\n"


def test_patch_size_limit_is_enforced(tmp_path):
    validator = PatchValidator(tmp_path)

    result = validator.validate_patch(
        "src/example.py",
        "x = 1\n" * 100_000,
    )

    assert result.passed is False
    assert any("size limit" in error.lower() for error in result.errors)
