"""Central application and AWS configuration management."""

import os
import re
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent

load_dotenv(PROJECT_ROOT / ".env", override=False)

SNS_TOPIC_ARN_PATTERN = re.compile(
    r"arn:(?:aws|aws-us-gov|aws-cn):sns:"
    r"[a-z0-9-]+:\d{12}:[A-Za-z0-9_.-]{1,256}"
)


@dataclass(frozen=True)
class Settings:
    """Application settings loaded from environment variables."""

    app_env: str
    project_name: str
    aws_region: str
    aws_profile: str | None
    s3_bucket_name: str | None
    glue_database_name: str
    bedrock_model_id: str | None
    bedrock_region: str
    log_level: str
    athena_workgroup: str = "primary"
    athena_results_location: str | None = None
    athena_catalog_name: str = "AwsDataCatalog"
    s3_lakehouse_prefix: str = "banking-lakehouse"
    sns_topic_arn: str | None = None
    sns_region: str = "ap-south-1"
    dynamodb_workflow_table: str | None = None
    dynamodb_repair_table: str | None = None
    s3_recovery_document_prefix: str = "banking-recovery"

    @classmethod
    def from_env(cls) -> "Settings":
        """Load and validate application settings."""

        app_env = os.getenv("APP_ENV", "local").strip().lower()
        if app_env not in {"local", "aws"}:
            raise ValueError("APP_ENV must be either 'local' or 'aws'.")

        log_level = os.getenv("LOG_LEVEL", "INFO").strip().upper()
        allowed_log_levels = {
            "DEBUG",
            "INFO",
            "WARNING",
            "ERROR",
            "CRITICAL",
        }
        if log_level not in allowed_log_levels:
            raise ValueError(f"LOG_LEVEL must be one of: {', '.join(sorted(allowed_log_levels))}.")

        aws_region = os.getenv("AWS_REGION", "ap-south-1").strip()
        bedrock_region = os.getenv("BEDROCK_REGION", "ap-south-1").strip()

        if not aws_region:
            raise ValueError("AWS_REGION must not be empty.")

        if not bedrock_region:
            raise ValueError("BEDROCK_REGION must not be empty.")

        project_name = os.getenv(
            "PROJECT_NAME",
            "self-healing-banking-data-pipeline",
        ).strip()

        glue_database_name = os.getenv(
            "GLUE_DATABASE_NAME",
            "banking_lakehouse",
        ).strip()

        if not project_name:
            raise ValueError("PROJECT_NAME must not be empty.")

        if not glue_database_name:
            raise ValueError("GLUE_DATABASE_NAME must not be empty.")

        athena_workgroup = os.getenv("ATHENA_WORKGROUP", "primary").strip()
        athena_catalog_name = os.getenv(
            "ATHENA_CATALOG_NAME",
            "AwsDataCatalog",
        ).strip()

        if not athena_workgroup:
            raise ValueError("ATHENA_WORKGROUP must not be empty.")

        if not athena_catalog_name:
            raise ValueError("ATHENA_CATALOG_NAME must not be empty.")

        athena_results_location = os.getenv("ATHENA_RESULTS_LOCATION", "").strip() or None

        if athena_results_location is not None:
            if not athena_results_location.startswith("s3://"):
                raise ValueError(
                    "ATHENA_RESULTS_LOCATION must be an S3 URI beginning with 's3://'."
                )

            if athena_results_location == "s3://":
                raise ValueError("ATHENA_RESULTS_LOCATION must include an S3 bucket name.")

        s3_lakehouse_prefix = (
            os.getenv(
                "S3_LAKEHOUSE_PREFIX",
                "banking-lakehouse",
            )
            .strip()
            .strip("/")
        )

        if not s3_lakehouse_prefix:
            raise ValueError("S3_LAKEHOUSE_PREFIX must not be empty.")

        if s3_lakehouse_prefix.startswith("s3://"):
            raise ValueError("S3_LAKEHOUSE_PREFIX must be a bucket-relative prefix, not an S3 URI.")

        if any(part in {".", ".."} for part in s3_lakehouse_prefix.replace("\\", "/").split("/")):
            raise ValueError("S3_LAKEHOUSE_PREFIX must not contain traversal segments.")

        s3_recovery_document_prefix = (
            os.getenv(
                "S3_RECOVERY_DOCUMENT_PREFIX",
                "banking-recovery",
            )
            .strip()
            .strip("/")
        )

        if not s3_recovery_document_prefix:
            raise ValueError("S3_RECOVERY_DOCUMENT_PREFIX must not be empty.")

        if s3_recovery_document_prefix.startswith("s3://"):
            raise ValueError(
                "S3_RECOVERY_DOCUMENT_PREFIX must be a bucket-relative prefix, not an S3 URI."
            )

        if any(
            part in {".", ".."}
            for part in s3_recovery_document_prefix.replace("\\", "/").split("/")
        ):
            raise ValueError("S3_RECOVERY_DOCUMENT_PREFIX must not contain traversal segments.")

        sns_topic_arn = os.getenv("SNS_TOPIC_ARN", "").strip() or None
        sns_region = os.getenv("SNS_REGION", aws_region).strip()

        if not sns_region:
            raise ValueError("SNS_REGION must not be empty.")

        if sns_topic_arn is not None:
            if not SNS_TOPIC_ARN_PATTERN.fullmatch(sns_topic_arn):
                raise ValueError("SNS_TOPIC_ARN must be a valid Amazon SNS topic ARN.")

        aws_profile = os.getenv("AWS_PROFILE", "").strip() or None
        s3_bucket_name = os.getenv("S3_BUCKET_NAME", "").strip() or None
        bedrock_model_id = os.getenv("BEDROCK_MODEL_ID", "").strip() or None
        dynamodb_workflow_table = os.getenv("DYNAMODB_WORKFLOW_TABLE", "").strip() or None
        dynamodb_repair_table = os.getenv("DYNAMODB_REPAIR_TABLE", "").strip() or None

        return cls(
            app_env=app_env,
            project_name=project_name,
            aws_region=aws_region,
            aws_profile=aws_profile,
            s3_bucket_name=s3_bucket_name,
            glue_database_name=glue_database_name,
            bedrock_model_id=bedrock_model_id,
            bedrock_region=bedrock_region,
            log_level=log_level,
            athena_workgroup=athena_workgroup,
            athena_results_location=athena_results_location,
            athena_catalog_name=athena_catalog_name,
            s3_lakehouse_prefix=s3_lakehouse_prefix,
            sns_topic_arn=sns_topic_arn,
            sns_region=sns_region,
            dynamodb_workflow_table=dynamodb_workflow_table,
            dynamodb_repair_table=dynamodb_repair_table,
            s3_recovery_document_prefix=s3_recovery_document_prefix,
        )


def get_settings() -> Settings:
    """Return current settings, allowing environment changes to be reloaded."""
    load_dotenv(PROJECT_ROOT / ".env", override=False)
    return Settings.from_env()


_settings = get_settings()

DATA_DIR = PROJECT_ROOT / "data"

RAW_DATA_DIR = DATA_DIR / "raw"
BRONZE_DATA_DIR = DATA_DIR / "bronze"
SILVER_DATA_DIR = DATA_DIR / "silver"
GOLD_DATA_DIR = DATA_DIR / "gold"
QUARANTINE_DATA_DIR = DATA_DIR / "quarantine"
RECOVERY_DATA_DIR = DATA_DIR / "recovery"

APP_ENV = _settings.app_env
PROJECT_NAME = _settings.project_name
LOG_LEVEL = _settings.log_level

AWS_REGION = _settings.aws_region
AWS_PROFILE = _settings.aws_profile
S3_BUCKET_NAME = _settings.s3_bucket_name
S3_LAKEHOUSE_PREFIX = _settings.s3_lakehouse_prefix
S3_RECOVERY_DOCUMENT_PREFIX = _settings.s3_recovery_document_prefix
GLUE_DATABASE_NAME = _settings.glue_database_name
BEDROCK_MODEL_ID = _settings.bedrock_model_id
BEDROCK_REGION = _settings.bedrock_region

ATHENA_WORKGROUP = _settings.athena_workgroup
ATHENA_RESULTS_LOCATION = _settings.athena_results_location
ATHENA_CATALOG_NAME = _settings.athena_catalog_name

SNS_TOPIC_ARN = _settings.sns_topic_arn
SNS_REGION = _settings.sns_region
DYNAMODB_WORKFLOW_TABLE = _settings.dynamodb_workflow_table
DYNAMODB_REPAIR_TABLE = _settings.dynamodb_repair_table
