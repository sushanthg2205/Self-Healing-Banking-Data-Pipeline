import numpy as np
import pytest

from src.generators.account_generator import generate_accounts
from src.generators.branch_generator import generate_branches
from src.generators.customer_generator import generate_customers
from src.generators.data_validation import (
    validate_foreign_key,
    validate_positive_amounts,
    validate_primary_key,
)
from src.generators.loan_generator import generate_loans
from src.generators.payment_generator import generate_payments
from src.generators.transaction_generator import generate_transactions


def test_branch_generator():
    branches = generate_branches(20)

    assert len(branches) == 20
    assert branches["branch_id"].is_unique
    assert branches["city"].notna().all()


def test_customer_generator():
    branches = generate_branches(10)

    customers = generate_customers(
        100,
        branch_ids=branches["branch_id"].to_numpy(),
    )

    assert len(customers) == 100
    assert customers["customer_id"].is_unique

    validate_foreign_key(
        customers,
        "branch_id",
        branches,
        "branch_id",
        "Customer to branch",
    )


def test_customer_generator_accepts_list_branch_ids():
    branch_ids = ["BR00001", "BR00002"]

    customers = generate_customers(20, branch_ids=branch_ids)

    assert len(customers) == 20
    assert customers["branch_id"].isin(branch_ids).all()


def test_customer_generator_rejects_missing_branch_ids():
    with pytest.raises(ValueError, match="At least one branch ID is required"):
        generate_customers(10, branch_ids=None)


def test_customer_generator_rejects_empty_branch_ids():
    with pytest.raises(ValueError, match="At least one branch ID is required"):
        generate_customers(10, branch_ids=[])


def test_customer_generator_rejects_duplicate_branch_ids():
    with pytest.raises(ValueError, match="Branch IDs must be unique"):
        generate_customers(10, branch_ids=["BR00001", "BR00001"])


@pytest.mark.parametrize(
    "branch_ids",
    [
        [None],
        [123],
        ["BR00001", None],
    ],
)
def test_customer_generator_rejects_non_string_branch_ids(branch_ids):
    with pytest.raises(ValueError, match="Every branch ID must be a non-null string"):
        generate_customers(10, branch_ids=branch_ids)


@pytest.mark.parametrize(
    "branch_ids",
    [
        [""],
        ["   "],
    ],
)
def test_customer_generator_rejects_blank_branch_ids(branch_ids):
    with pytest.raises(ValueError, match="Branch IDs must not be empty"):
        generate_customers(10, branch_ids=branch_ids)


@pytest.mark.parametrize(
    "branch_ids",
    [
        [" BR00001"],
        ["BR00001 "],
    ],
)
def test_customer_generator_rejects_surrounding_whitespace(branch_ids):
    with pytest.raises(ValueError, match="leading or trailing whitespace"):
        generate_customers(10, branch_ids=branch_ids)


def test_account_generator():
    branches = generate_branches(10)

    customers = generate_customers(
        100,
        branch_ids=branches["branch_id"].to_numpy(),
    )

    accounts = generate_accounts(
        200,
        customer_ids=customers["customer_id"].to_numpy(),
        branch_ids=branches["branch_id"].to_numpy(),
    )

    assert len(accounts) == 200
    assert accounts["account_id"].is_unique
    assert accounts["account_number"].is_unique

    validate_foreign_key(
        accounts,
        "customer_id",
        customers,
        "customer_id",
        "Account to customer",
    )

    validate_positive_amounts(accounts, "balance", "Accounts")


def test_transaction_generator():
    accounts = generate_accounts(
        100,
        customer_ids=np.array(["CUST0000001"]),
        branch_ids=np.array(["BR00001"]),
    )

    transactions = generate_transactions(
        500,
        account_ids=accounts["account_id"].to_numpy(),
    )

    assert len(transactions) == 500
    assert transactions["transaction_id"].is_unique

    validate_foreign_key(
        transactions,
        "account_id",
        accounts,
        "account_id",
        "Transaction to account",
    )

    validate_positive_amounts(transactions, "amount", "Transactions")


def test_loan_generator():
    customers = np.array([f"CUST{i:07d}" for i in range(1, 101)])
    accounts = np.array([f"ACC{i:08d}" for i in range(1, 101)])

    loans = generate_loans(
        50,
        customer_ids=customers,
        account_ids=accounts,
    )

    assert len(loans) == 50
    assert loans["loan_id"].is_unique

    assert loans["principal_amount"].gt(0).all()
    assert loans["outstanding_amount"].ge(0).all()


def test_payment_generator():
    transaction_ids = np.array([f"TXN{i:010d}" for i in range(1, 101)])
    transaction_amounts = np.arange(100, 200, dtype=float)

    payments = generate_payments(
        200,
        transaction_ids=transaction_ids,
        transaction_amounts=transaction_amounts,
    )

    assert len(payments) == 200
    assert payments["payment_id"].is_unique
    assert payments["transaction_id"].isin(transaction_ids).all()

    validate_positive_amounts(payments, "payment_amount", "Payments")


def test_primary_key_validation():
    branches = generate_branches(10)

    validate_primary_key(
        branches,
        "branch_id",
        "Branches",
    )
