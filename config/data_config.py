from config.settings import RAW_DATA_DIR

RANDOM_SEED = 42

DATASET_SIZES = {
    "branches": 500,
    "customers": 100_000,
    "accounts": 150_000,
    "transactions": 1_000_000,
    "loans": 50_000,
    "payments": 200_000,
}

BANKING_DATA_DIR = RAW_DATA_DIR / "banking"

for directory in DATASET_SIZES:
    (BANKING_DATA_DIR / directory).mkdir(parents=True, exist_ok=True)

CURRENCY = "INR"

TRANSACTION_TYPES = [
    "DEPOSIT",
    "WITHDRAWAL",
    "TRANSFER",
    "UPI",
    "NEFT",
    "RTGS",
    "CARD_PAYMENT",
]

ACCOUNT_TYPES = [
    "SAVINGS",
    "CURRENT",
    "SALARY",
    "FIXED_DEPOSIT",
]

ACCOUNT_STATUSES = [
    "ACTIVE",
    "INACTIVE",
    "FROZEN",
]

LOAN_TYPES = [
    "PERSONAL",
    "HOME",
    "VEHICLE",
    "EDUCATION",
    "BUSINESS",
]

LOAN_STATUSES = [
    "ACTIVE",
    "CLOSED",
    "DEFAULTED",
]

PAYMENT_STATUSES = [
    "SUCCESS",
    "PENDING",
    "FAILED",
]

CUSTOMER_STATUSES = [
    "ACTIVE",
    "INACTIVE",
]
