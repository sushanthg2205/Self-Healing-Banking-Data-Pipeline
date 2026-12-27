# Self-Healing Banking Data Pipeline

### AI-Assisted Failure Investigation, Data Quality Monitoring and Controlled Recovery



An enterprise-oriented data engineering project that demonstrates how banking data pipelines can detect data quality failures, investigate incidents, generate code repair proposals, manage human approvals, and coordinate controlled recovery workflows.



**Development approach:** Local-first, with AWS-ready integration components.



---



## 1. Project Overview



Banking data platforms process large volumes of customer, account, transaction, loan and payment information. A data pipeline failure can result in inaccurate reports, incomplete analytics, delayed processing and operational risk.



This project implements a self-healing pipeline framework designed to:



1. Generate synthetic banking datasets.

2. Ingest data into a Bronze, Silver and Gold lakehouse architecture.

3. Detect data quality violations.

4. Create and track data quality incidents.

5. Investigate failures and identify likely causes.

6. Generate and validate repair proposals.

7. Support human approval before controlled recovery actions.

8. Track workflow execution, notifications and operational metrics.

9. Reconcile persistent workflow and repair records.

10. Produce operational and persistence health reports.



The project is developed and tested locally. AWS integration components are implemented and tested using mocks, but the project has not been deployed to an AWS account.



---



## 2. Architecture



```mermaid

flowchart TD

&#x20;   A\["Synthetic Banking Data"] --> B\["Raw Data Layer"]

&#x20;   B --> C\["Bronze Ingestion"]

&#x20;   C --> D\["Silver Transformation"]

&#x20;   D --> E\["Data Quality Monitoring"]

&#x20;   E --> F{"Quality Checks"}

&#x20;   F -->|Passed| G\["Gold Analytics"]

&#x20;   F -->|Failed| H\["Incident Store"]

&#x20;   H --> I\["AI-Assisted Investigation"]

&#x20;   I --> J\["Repair Proposal Generation"]

&#x20;   J --> K\["Patch Validation"]

&#x20;   K --> L\["Human Approval"]

&#x20;   L --> M\["Controlled Recovery Workflow"]

&#x20;   M --> N\["Verification and Audit"]

&#x20;   N --> O\["Operational Monitoring"]

&#x20;   O --> P\["Health Reports"]

```



### Main architecture layers



| Layer | Responsibility |

|---|---|

| Raw | Original generated banking datasets |

| Bronze | Ingested and batch-organized source data |

| Silver | Validated and transformed datasets |

| Gold | Analytics-ready banking datasets |

| Quarantine | Records isolated for quality failures |

| Recovery | Incidents, investigations, repair proposals and workflow records |



**Important implementation detail:** The local lakehouse currently uses Python, pandas and Parquet. The architecture includes AWS-ready integration interfaces, but the local implementation does not represent a live AWS Glue, Spark, Iceberg or Athena deployment.



---



## 3. Technology Stack



### Core engineering



\- Python 3.11+

\- Pandas

\- NumPy

\- PyArrow

\- Parquet

\- DuckDB

\- SQL

\- JSON

\- Pytest

\- Ruff



### AWS-ready integrations



\- Amazon S3

\- AWS Glue Data Catalog

\- Amazon Athena

\- AWS Lambda

\- AWS Step Functions

\- Amazon DynamoDB

\- Amazon Bedrock

\- Amazon SNS

\- Amazon CloudWatch

\- AWS CloudFormation

\- Amazon ECR

\- AWS IAM

\- Boto3



### Development and packaging



\- Git

\- GitHub

\- Docker

\- PowerShell

\- Windows 11



---



## 4. Synthetic Banking Dataset



The project generates synthetic banking data for development and testing. No real customer or banking records are used.



| Dataset | Records |

|---|---:|

| Branches | 500 |

| Customers | 100,000 |

| Accounts | 150,000 |

| Transactions | 1,000,000 |

| Loans | 50,000 |

| Payments | 200,000 |

| **Total** | **1,500,500** |



The generators and validation modules support data creation and consistency checks.



---



## 5. Major Features



### 5.1 Banking Data Generation



\- Synthetic banking record generation.

\- Multiple related banking datasets.

\- Primary-key and foreign-key validation.

\- Financial and payment consistency checks.



### 5.2 Lakehouse Processing



\- Raw-to-Bronze ingestion.

\- Silver transformation.

\- Gold analytics generation.

\- Batch-aware storage organization.

\- Local Parquet storage.



### 5.3 Data Quality Monitoring



\- Configurable data quality rules.

\- Missing-value and duplicate checks.

\- Business-rule validation.

\- Severity-based incident classification.

\- Incident persistence.



The implemented monitoring demonstration includes 28 data quality rules and injected failure scenarios.



### 5.4 AI-Assisted Failure Investigation



\- Incident context collection.

\- Failure diagnosis.

\- Investigation reports.

\- Knowledge-base support.

\- Provider abstraction for future managed AI integration.



The local investigation baseline uses deterministic logic. The Bedrock integration is an AWS-ready provider implementation tested with mocks; no live Bedrock inference has been performed.



### 5.5 Controlled Code Repair



\- Repair proposal generation.

\- Patch validation.

\- Repair proposal persistence.

\- Proposal versioning.

\- Optimistic concurrency checks.

\- Backup and recovery support.

\- Verification and rollback components.



Repair proposals are not automatically applied without the required approval and validation steps.



### 5.6 Recovery Workflow Orchestration



\- Workflow creation and lifecycle tracking.

\- Human approval handling.

\- Idempotency support.

\- Callback and task-token abstractions.

\- Workflow and repair repositories.

\- AWS Step Functions state machine definition.



### 5.7 Monitoring and Notifications



\- Operational event logging.

\- Metrics collection.

\- Operational reports.

\- Local notification queue.

\- SNS provider abstraction.

\- Persistence reconciliation.

\- Scheduled health-check Lambda implementation.


### 5.8 End-to-End Local Recovery Demonstration

The project includes an isolated local demonstration of its human-in-the-loop recovery lifecycle.

The demonstration integrates the existing workflow orchestration, repair validation, approval service, repair engine, verification service, and audit logging components.

**Demonstrated lifecycle:**

1. Prepare a synthetic incident and repair proposal.
2. Validate the proposed Python patch using syntax and Ruff checks.
3. Require explicit human approval before execution.
4. Apply the approved patch inside an isolated demonstration workspace.
5. Create a backup and record SHA-256 hashes.
6. Run automated tests against the repaired code.
7. Record workflow status, repair status, actors, and audit events.
8. Automatically attempt rollback if verification fails.

**Verified local demonstration:**

| Check | Result |
|---|---|
| Workflow status | COMPLETED |
| Repair status | APPLIED |
| Patch validation | PASSED |
| Automated tests | 3 passed |
| Failed tests | 0 |
| Backup creation | Verified |
| Audit events | Approval and application recorded |
| Original project source | Unmodified |

The demonstration uses a synthetic fee calculation and an isolated workspace. It does not modify the actual banking pipeline source files or automatically approve existing repair proposals.

Runtime artifacts are stored under `data/demo/` and excluded from Git.




---



## 6. Persistence and Reliability



The project implements local and AWS-oriented persistence components.



### Local persistence



\- JSON-based workflow repository.

\- JSON-based repair proposal repository.

\- Local document and report storage.

\- Version checks for stale updates.



### AWS-ready persistence



\- S3 JSON document storage.

\- DynamoDB workflow repository.

\- DynamoDB repair repository.

\- DynamoDB idempotency storage.

\- DynamoDB task-token storage.

\- S3/DynamoDB persistence reconciliation.



The DynamoDB repository implementations use conditional writes and optimistic version checks. Their behavior is covered by unit tests with mocked or in-memory dependencies.



The reconciliation implementation is read-only. It identifies missing, orphaned, malformed and duplicate persistence references; it does not automatically delete or repair records.



---



## 7. Project Structure



```text

Self-Healing-Banking-Data-Pipeline/

│

├── aws/

│   ├── cloudformation/

│   │   └── persistence_health_check.yaml

│   ├── lambda/

│   │   └── persistence-health-check/

│   │       ├── Dockerfile

│   │       └── requirements.txt

│   └── step_functions/

│       └── banking_recovery_state_machine.json

│

├── config/

│   ├── data_config.py

│   ├── lakehouse_config.py

│   ├── logging_config.py

│   └── settings.py

│

├── data/

│   ├── raw/

│   ├── bronze/

│   ├── silver/

│   ├── gold/

│   ├── quarantine/

│   ├── catalog/

│   └── recovery/

│

├── docs/

│   └── aws/

│       └── persistence_health_check_deployment_runbook.md

│

├── scripts/

│   ├── generate_operational_report.py

│   ├── generate_repair_proposals.py

│   ├── manage_repairs.py

│   ├── manage_workflow_approval.py

│   ├── register_lakehouse_catalog.py

│   ├── run_data_quality_monitor.py

│   ├── run_incident_investigation.py

│   ├── run_recovery_workflow.py

│   ├── simulate_data_quality_failures.py

│   └── validate_banking_data.py

│

├── src/

│   ├── ai_investigator/

│   ├── code_repair/

│   ├── data_quality/

│   ├── failure_detection/

│   ├── generators/

│   ├── iceberg/

│   ├── ingestion/

│   ├── lakehouse/

│   ├── monitoring/

│   ├── notifications/

│   ├── orchestration/

│   ├── recovery/

│   ├── storage/

│   └── transformations/

│

├── tests/

│   ├── failure_scenarios/

│   ├── integration/

│   └── unit/

│

├── .env.example

├── .gitignore

├── pyproject.toml

├── requirements.txt

└── README.md

```



Generated datasets, local recovery records, environment files and Python cache directories are excluded from Git.



---



## 8. Local Setup



### Prerequisites



\- Windows 10/11 or a compatible operating system.

\- Python 3.11 or newer.

\- Git.

\- Docker Desktop (for the container build demonstration).



### Clone the repository



```powershell

git clone https://github.com/YOUR_USERNAME/Self-Healing-Banking-Data-Pipeline.git



cd Self-Healing-Banking-Data-Pipeline

```



Replace `YOUR_USERNAME` with your GitHub username after publishing the repository.



### Create a virtual environment



```powershell

py -3.11 -m venv .venv



.\\.venv\\Scripts\\Activate.ps1

```



### Install dependencies



```powershell

python -m pip install --upgrade pip



pip install -r requirements.txt

```



### Configure environment variables



```powershell

Copy-Item .env.example .env

```



Review `.env` and configure local development settings.



Do not commit `.env` or credentials to Git.



---



## 9. Running the Project



The `scripts/` directory contains separate entry points for the project workflows.



Examples:



```powershell

python scripts/validate_banking_data.py --help

```



```powershell

python scripts/run_data_quality_monitor.py --help

```



```powershell

python scripts/simulate_data_quality_failures.py --help

```



```powershell

python scripts/run_incident_investigation.py --help

```



```powershell

python scripts/generate_repair_proposals.py --help

```



```powershell

python scripts/run_recovery_workflow.py --help

```



Use the supported arguments shown by each script's help output.



### Persistence health-check CLI



```powershell

python -m src.monitoring.persistence_health_check_cli --help

```



The current persistence reconciliation health check requires AWS DynamoDB and S3 repository implementations. It deliberately reports an error when invoked against unsupported local repositories rather than reporting a false successful reconciliation.



---



## 10. Testing and Code Quality


### Local end-to-end recovery demonstration

Run the isolated recovery demonstration from the project root:

```powershell
# Prepare a new isolated demonstration
python -m scripts.run_local_recovery_demo prepare

# Inspect workflow and repair status
python -m scripts.run_local_recovery_demo status

# Explicitly approve the validated proposal
python -m scripts.run_local_recovery_demo approve `
    --actor "local-demo-reviewer" `
    --reason "Reviewed the isolated synthetic repair."

# Execute the approved repair and verify it
python -m scripts.run_local_recovery_demo execute `
    --actor "local-demo-operator"
```

Approval and execution are separate operations. Execution requires an explicitly approved repair.

The demonstration creates a unique workspace under `data/demo/runs/`, including source files, tests, backups, manifests, and audit records.




Run the complete test suite:



```powershell

python -m pytest -q

```



Run lint checks:



```powershell

ruff check .

```



Verify formatting:



```powershell

ruff format --check .

```



Compile project modules:



```powershell

python -m compileall -q config src tests

```



Check installed dependency consistency:



```powershell

python -m pip check

```



### Verified testing results



The latest recorded full regression run completed with:



**959 tests passed.**



Additional verification included:



\- Ruff checks passed.

\- Ruff formatting checks passed.

\- Python compile checks passed.

\- Dependency consistency checks passed.

\- CloudFormation lint validation passed.



After removing an accidental duplicate text file, the focused repair repository tests were rerun successfully: **23 passed**.



The complete regression suite should be rerun before the final release.



---



## 11. Docker: Persistence Health-Check Lambda



The project includes an AWS Lambda container image definition.



Build the image locally:



```powershell

docker build --platform linux/amd64 -t banking-persistence-health-check:latest -f aws/lambda/persistence-health-check/Dockerfile .

```



Verify the image:



```powershell

docker image inspect banking-persistence-health-check:latest

```



The container's Python dependencies and Lambda handler import were successfully validated locally.



This is a local container build. It has not been pushed to Amazon ECR or deployed to AWS Lambda.



---



## 12. AWS Deployment Readiness



The repository contains AWS-oriented implementation artifacts:



\- CloudFormation template for a scheduled persistence health check.

\- Lambda container image definition.

\- Step Functions recovery workflow definition.

\- S3 and DynamoDB storage adapters.

\- Athena and Glue Catalog providers.

\- Bedrock investigation provider.

\- SNS notification provider.

\- AWS deployment runbook.



**Current deployment status: Not deployed.**



The AWS integrations have been developed and tested locally using mocks and injected dependencies. No live AWS credentials, provisioned AWS resources, managed-service execution or production deployment have been verified.



A real deployment requires an AWS account, appropriate IAM permissions, resource provisioning, container publishing, configuration and integration testing.



---



## 13. Important Engineering Limitations



This repository is a local-first engineering prototype, not a production banking platform.



Before production use, additional work is required:



\- Real AWS integration and end-to-end cloud testing.

\- Production authentication and authorization.

\- Secrets and encryption management.

\- Distributed concurrency and recovery validation.

\- Isolated repair artifact validation and deployment.

\- Stronger operational alerting and observability.

\- Load, performance and resilience testing.

\- Security review and compliance assessment.



Repair proposals should be reviewed and approved before any production deployment. The local repair engine must not be treated as a production Lambda deployment mechanism.



---



## 14. Future Enhancements



1. Complete a reproducible local end-to-end failure and recovery demonstration.

2. Add a local persistence reconciliation implementation.

3. Complete Docker-based local orchestration.

4. Add GitHub Actions CI/CD for automated tests and code quality.

5. Improve the operational dashboard and incident visualization.

6. Integrate a real Bedrock model when AWS access becomes available.

7. Deploy and validate AWS-managed services when an account is available.



---



## 15. Project Objective



The objective is to demonstrate practical AI Data Engineering skills across:



\- Large-scale synthetic data generation.

\- Lakehouse design and data transformation.

\- Data quality engineering.

\- Failure detection and investigation.

\- AI-assisted repair proposal generation.

\- Human-in-the-loop recovery orchestration.

\- Persistence reliability and monitoring.

\- AWS-oriented architecture and infrastructure as code.

\- Automated testing and code quality.



**Project status:** Local-first implementation with AWS-ready integration components. Full cloud deployment remains future work.



---



## License



Add an appropriate open-source license before publicly distributing this project. Do not imply that the project is licensed until a


## Dashboard Screenshots

### 1. Banking Operations Overview
![Banking Overview](screenshots/01-banking-overview.png)

### 2. Incident Analytics
![Incident Charts](screenshots/02-incident-charts.png)

### 3. Incident Investigation
![Incident Investigation](screenshots/03-incident-investigation.png)

### 4. Repair Management
![Repair Management](screenshots/04-repair-management.png)

### 5. Workflow History
![Workflow History](screenshots/05-workflow-history.png)

### 6. System Health
![System Health](screenshots/06-system-health.png)

