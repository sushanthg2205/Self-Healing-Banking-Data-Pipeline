"""Default data quality rules for the synthetic banking lakehouse."""

from src.data_quality.models import QualityRule, Severity


def build_default_rules() -> list[QualityRule]:
    """Build the default banking data quality rule catalogue."""
    rules = []

    def add(
        rule_id,
        dataset,
        column,
        rule_type,
        severity,
        description,
        **params,
    ):
        rules.append(
            QualityRule(
                rule_id=rule_id,
                dataset_name=dataset,
                column=column,
                rule_type=rule_type,
                severity=severity,
                description=description,
                params=params,
            )
        )

    # Branches
    add(
        "BR001",
        "branches",
        "branch_id",
        "not_null",
        Severity.CRITICAL,
        "Branch primary key must not be null.",
    )
    add(
        "BR002",
        "branches",
        "branch_id",
        "unique",
        Severity.CRITICAL,
        "Branch primary key must be unique.",
    )

    # Customers
    add(
        "CU001",
        "customers",
        "customer_id",
        "not_null",
        Severity.CRITICAL,
        "Customer primary key must not be null.",
    )
    add(
        "CU002",
        "customers",
        "customer_id",
        "unique",
        Severity.CRITICAL,
        "Customer primary key must be unique.",
    )
    add(
        "CU003",
        "customers",
        "branch_id",
        "not_null",
        Severity.HIGH,
        "Customer must reference a branch.",
    )
    add(
        "CU004",
        "customers",
        "branch_id",
        "foreign_key",
        Severity.HIGH,
        "Customer branch must exist.",
        reference_dataset="branches",
        reference_column="branch_id",
    )
    add(
        "CU005",
        "customers",
        "email",
        "not_null",
        Severity.MEDIUM,
        "Customer email must not be null.",
    )

    # Accounts
    add(
        "AC001",
        "accounts",
        "account_id",
        "not_null",
        Severity.CRITICAL,
        "Account primary key must not be null.",
    )
    add(
        "AC002",
        "accounts",
        "account_id",
        "unique",
        Severity.CRITICAL,
        "Account primary key must be unique.",
    )
    add(
        "AC003",
        "accounts",
        "customer_id",
        "foreign_key",
        Severity.HIGH,
        "Account customer must exist.",
        reference_dataset="customers",
        reference_column="customer_id",
    )
    add(
        "AC004",
        "accounts",
        "branch_id",
        "foreign_key",
        Severity.HIGH,
        "Account branch must exist.",
        reference_dataset="branches",
        reference_column="branch_id",
    )
    add(
        "AC005",
        "accounts",
        "balance",
        "non_negative",
        Severity.HIGH,
        "Account balance must not be negative.",
    )

    # Transactions
    add(
        "TR001",
        "transactions",
        "transaction_id",
        "not_null",
        Severity.CRITICAL,
        "Transaction primary key must not be null.",
    )
    add(
        "TR002",
        "transactions",
        "transaction_id",
        "unique",
        Severity.CRITICAL,
        "Transaction primary key must be unique.",
    )
    add(
        "TR003",
        "transactions",
        "account_id",
        "foreign_key",
        Severity.HIGH,
        "Transaction account must exist.",
        reference_dataset="accounts",
        reference_column="account_id",
    )
    add(
        "TR004",
        "transactions",
        "amount",
        "positive",
        Severity.HIGH,
        "Transaction amount must be greater than zero.",
    )
    add(
        "TR005",
        "transactions",
        "transaction_status",
        "accepted_values",
        Severity.MEDIUM,
        "Transaction status must be recognized.",
        values=["SUCCESS", "PENDING", "FAILED"],
    )

    # Loans
    add(
        "LO001",
        "loans",
        "loan_id",
        "not_null",
        Severity.CRITICAL,
        "Loan primary key must not be null.",
    )
    add(
        "LO002",
        "loans",
        "loan_id",
        "unique",
        Severity.CRITICAL,
        "Loan primary key must be unique.",
    )
    add(
        "LO003",
        "loans",
        "customer_id",
        "foreign_key",
        Severity.HIGH,
        "Loan customer must exist.",
        reference_dataset="customers",
        reference_column="customer_id",
    )
    add(
        "LO004",
        "loans",
        "account_id",
        "foreign_key",
        Severity.HIGH,
        "Loan account must exist.",
        reference_dataset="accounts",
        reference_column="account_id",
    )
    add(
        "LO005",
        "loans",
        "principal_amount",
        "positive",
        Severity.HIGH,
        "Loan principal must be greater than zero.",
    )
    add(
        "LO006",
        "loans",
        "outstanding_amount",
        "non_negative",
        Severity.HIGH,
        "Outstanding loan amount cannot be negative.",
    )

    # Payments
    add(
        "PA001",
        "payments",
        "payment_id",
        "not_null",
        Severity.CRITICAL,
        "Payment primary key must not be null.",
    )
    add(
        "PA002",
        "payments",
        "payment_id",
        "unique",
        Severity.CRITICAL,
        "Payment primary key must be unique.",
    )
    add(
        "PA003",
        "payments",
        "transaction_id",
        "foreign_key",
        Severity.HIGH,
        "Payment transaction must exist.",
        reference_dataset="transactions",
        reference_column="transaction_id",
    )
    add(
        "PA004",
        "payments",
        "payment_amount",
        "positive",
        Severity.HIGH,
        "Payment amount must be greater than zero.",
    )
    add(
        "PA005",
        "payments",
        "payment_status",
        "accepted_values",
        Severity.MEDIUM,
        "Payment status must be recognized.",
        values=["SUCCESS", "PENDING", "FAILED"],
    )

    return rules
