from types import SimpleNamespace

import pytest

from scripts import manage_repairs


class FakeService:
    """Record service calls without changing project files."""

    def __init__(self):
        self.calls = []

    def list_proposals(self, **kwargs):
        self.calls.append(("list", kwargs))
        return []

    def get_proposal(self, repair_id):
        self.calls.append(("show", {"repair_id": repair_id}))
        return SimpleNamespace(to_dict=lambda: {"repair_id": repair_id})

    def validate_patch(self, **kwargs):
        self.calls.append(("validate", kwargs))
        return SimpleNamespace(
            repair_id=kwargs["repair_id"],
            status=SimpleNamespace(value="VALIDATED"),
            validation=SimpleNamespace(passed=True, errors=[]),
        )

    def approve(self, **kwargs):
        self.calls.append(("approve", kwargs))
        return SimpleNamespace(
            repair_id=kwargs["repair_id"],
            status=SimpleNamespace(value="APPROVED"),
            approved_by=kwargs["actor"],
        )

    def apply(self, **kwargs):
        self.calls.append(("apply", kwargs))
        return SimpleNamespace(
            repair_id=kwargs["repair_id"],
            status=SimpleNamespace(value="APPLIED"),
            validated_target_file="src/example.py",
            backup_file="backup/example.py.bak",
        )

    def verify(self, **kwargs):
        self.calls.append(("verify", kwargs))
        return SimpleNamespace(
            status="PASSED",
            to_dict=lambda: {"status": "PASSED"},
            rollback_attempted=False,
            rollback_succeeded=False,
        )

    def rollback(self, **kwargs):
        self.calls.append(("rollback", kwargs))
        return SimpleNamespace(
            repair_id=kwargs["repair_id"],
            status=SimpleNamespace(value="ROLLED_BACK"),
            rolled_back_by=kwargs["actor"],
        )


@pytest.fixture
def fake_service(monkeypatch):
    service = FakeService()
    monkeypatch.setattr(
        manage_repairs,
        "RepairRecoveryService",
        lambda: service,
    )
    return service


def test_parser_accepts_all_repair_commands():
    parser = manage_repairs.build_parser()

    command_arguments = [
        ["list"],
        ["show", "REP-TEST-001"],
        [
            "validate",
            "REP-TEST-001",
            "--target-file",
            "src/example.py",
            "--patch-file",
            "patch.py",
        ],
        [
            "approve",
            "REP-TEST-001",
            "--actor",
            "reviewer",
            "--reason",
            "Reviewed proposal",
        ],
        ["apply", "REP-TEST-001", "--actor", "reviewer"],
        ["verify", "REP-TEST-001", "--actor", "reviewer"],
        [
            "rollback",
            "REP-TEST-001",
            "--actor",
            "reviewer",
            "--reason",
            "Controlled rollback",
        ],
    ]

    for arguments in command_arguments:
        args = parser.parse_args(arguments)
        assert args.command == arguments[0]


def test_apply_requires_explicit_confirmation(fake_service):
    args = SimpleNamespace(
        command="apply",
        repair_id="REP-TEST-001",
        actor="reviewer",
        confirm=False,
    )

    with pytest.raises(ValueError, match="modifies a project source file"):
        manage_repairs.execute_command(args)

    assert fake_service.calls == []


def test_apply_calls_service_after_confirmation(fake_service):
    args = SimpleNamespace(
        command="apply",
        repair_id="REP-TEST-001",
        actor="reviewer",
        confirm=True,
    )

    result = manage_repairs.execute_command(args)

    assert result == 0
    assert fake_service.calls == [
        (
            "apply",
            {
                "repair_id": "REP-TEST-001",
                "actor": "reviewer",
            },
        )
    ]


def test_rollback_requires_explicit_confirmation(fake_service):
    args = SimpleNamespace(
        command="rollback",
        repair_id="REP-TEST-001",
        actor="reviewer",
        reason="Controlled rollback test",
        confirm=False,
    )

    with pytest.raises(ValueError, match="restores a project source file"):
        manage_repairs.execute_command(args)

    assert fake_service.calls == []


def test_rollback_calls_service_after_confirmation(fake_service):
    args = SimpleNamespace(
        command="rollback",
        repair_id="REP-TEST-001",
        actor="reviewer",
        reason="Controlled rollback test",
        confirm=True,
    )

    result = manage_repairs.execute_command(args)

    assert result == 0
    assert fake_service.calls == [
        (
            "rollback",
            {
                "repair_id": "REP-TEST-001",
                "actor": "reviewer",
                "reason": "Controlled rollback test",
            },
        )
    ]


def test_parser_requires_actor_for_apply():
    parser = manage_repairs.build_parser()

    with pytest.raises(SystemExit):
        parser.parse_args(["apply", "REP-TEST-001"])


def test_parser_requires_actor_and_reason_for_rollback():
    parser = manage_repairs.build_parser()

    with pytest.raises(SystemExit):
        parser.parse_args(["rollback", "REP-TEST-001"])


def test_parser_requires_target_and_patch_for_validation():
    parser = manage_repairs.build_parser()

    with pytest.raises(SystemExit):
        parser.parse_args(["validate", "REP-TEST-001"])


def test_parser_defaults_verification_to_tests():
    parser = manage_repairs.build_parser()

    args = parser.parse_args(
        [
            "verify",
            "REP-TEST-001",
            "--actor",
            "reviewer",
        ]
    )

    assert args.test_paths == ["tests"]


def test_parser_accepts_custom_verification_paths():
    parser = manage_repairs.build_parser()

    args = parser.parse_args(
        [
            "verify",
            "REP-TEST-001",
            "--actor",
            "reviewer",
            "--test-paths",
            "tests/unit",
            "tests/integration",
        ]
    )

    assert args.test_paths == ["tests/unit", "tests/integration"]
