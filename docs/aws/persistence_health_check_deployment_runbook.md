# Persistence Health Check — AWS Deployment and Operations Runbook

## 1. Purpose

This runbook describes how to deploy and operate the scheduled persistence
reconciliation health check for the Self-Healing Banking Data Pipeline.

The health check reconciles:

* Workflow metadata in DynamoDB against workflow JSON documents in S3.
* Repair metadata in DynamoDB against repair JSON documents in S3.
* Orphaned, missing, malformed, and duplicate document references.

The Lambda function performs read-only reconciliation against DynamoDB and
existing recovery documents in S3. It writes its report to a separate S3 prefix.

## 2. Deployment status

|Component|Status|
|-|-|
|Lambda handler|Implemented and locally tested|
|Lambda Docker image|Built locally|
|Container dependency imports|Verified|
|CloudFormation template|Created and cfn-lint validated|
|IAM policy|Defined|
|EventBridge schedule|Defined|
|SQS dead-letter queue|Defined|
|ECR image publishing|Pending|
|AWS CloudFormation deployment|Pending|
--capabilities CAPABILITY_NAMED_IAM `
|Live AWS reconciliation|Pending|

Local validation does not prove successful AWS deployment.

## 3. Architecture

1. EventBridge invokes the Lambda function.
2. Lambda scans the workflow DynamoDB table.
3. Lambda scans the repair DynamoDB table.
4. Lambda lists objects under the recovery document prefix in S3.
5. Reconciliation identifies persistence inconsistencies.
6. The report builder generates a combined report.
7. Lambda writes the report to S3.
8. Lambda returns a report summary and output key.
9. Failed scheduled invocations are retried and eventually sent to the SQS DLQ.

The health check does not repair or delete repository records or S3 documents.

## 4. Prerequisites

Before deployment, confirm:

* An AWS account is available.
* AWS CLI v2 is installed and configured.
* Docker Desktop is running with the Linux container engine.
* The deployment identity can create the required AWS resources.
* The deployment identity can pass the Lambda execution role to Lambda.
* The existing S3 recovery bucket is available.
* The workflow and repair DynamoDB tables already exist.
* The Lambda image can be pushed to Amazon ECR.

The DynamoDB tables must be in the Lambda Region. The ECR repository must
also be in the Lambda Region. Using the same Region for S3 is recommended.

## 5. Required existing resources

|Resource|Purpose|
|-|-|
|S3 recovery bucket|Stores workflow and repair JSON documents|
|Workflow DynamoDB table|Stores workflow metadata|
|Repair DynamoDB table|Stores repair proposal metadata|
|ECR repository|Stores the Lambda container image|

CloudFormation creates the Lambda function, execution role, EventBridge
schedule, SQS DLQ, and CloudWatch log group. It does not create the existing
S3 bucket or DynamoDB tables.









## 6. Configure deployment variables



Replace the example values with your actual AWS account and resource details.



```powershell

$Region = "ap-south-1"

$AccountId = "<YOUR_AWS_ACCOUNT_ID>"

$RepositoryName = "banking-persistence-health-check"

$ImageTag = "latest"

$StackName = "banking-persistence-health-check"

$BucketName = "<YOUR_EXISTING_RECOVERY_BUCKET>"

$WorkflowTable = "<YOUR_WORKFLOW_DYNAMODB_TABLE>"

$RepairTable = "<YOUR_REPAIR_DYNAMODB_TABLE>"

$RecoveryPrefix = "banking-recovery"

```



Verify AWS credentials:



```powershell

aws sts get-caller-identity

aws configure get region

```



Do not continue until the returned AWS account and identity are correct.







## 7. Create the ECR repository



Check whether the repository already exists:



```powershell

aws ecr describe-repositories `

    --repository-names $RepositoryName `

    --region $Region

```



If it does not exist, create it:



```powershell

aws ecr create-repository `

    --repository-name $RepositoryName `

    --image-scanning-configuration scanOnPush=true `

    --region $Region

```



Authenticate Docker:



```powershell

aws ecr get-login-password --region $Region |

    docker login --username AWS --password-stdin "$AccountId.dkr.ecr.$Region.amazonaws.com"

```



## 8. Build and push the Lambda image



Build the image from the project root:



```powershell

docker build `

    -f aws/lambda/persistence-health-check/Dockerfile `

    -t "${RepositoryName}:${ImageTag}" .

```



Tag it for ECR:



```powershell

$ImageUri = "$AccountId.dkr.ecr.$Region.amazonaws.com/${RepositoryName}:${ImageTag}"



docker tag "${RepositoryName}:${ImageTag}" $ImageUri

```



Push the image:



```powershell

docker push $ImageUri

```



Confirm the image is available:



```powershell

aws ecr describe-images `

    --repository-name $RepositoryName `

    --region $Region

```





## 9. Validate and deploy CloudFormation



Validate the template locally:



```powershell

cfn-lint aws/cloudformation/persistence_health_check.yaml

```



Deploy the CloudFormation stack:



```powershell

aws cloudformation deploy `

    --template-file aws/cloudformation/persistence_health_check.yaml `

    --stack-name $StackName `

    --region $Region `

    --parameter-overrides `

        LambdaImageUri=$ImageUri `

        S3BucketName=$BucketName `

        S3RecoveryDocumentPrefix=$RecoveryPrefix `

        DynamoDBWorkflowTableName=$WorkflowTable `

        DynamoDBRepairTableName=$RepairTable

```



Inspect stack status:



```powershell

aws cloudformation describe-stacks `

    --stack-name $StackName `

    --region $Region

```



A successful deployment should report `CREATE_COMPLETE` or

`UPDATE_COMPLETE`.



Do not run deployment commands until AWS credentials, resource names,

and the ECR image URI have been verified.







## 10. Verify the deployed resources



Check the Lambda function:



```powershell

aws lambda get-function `

    --function-name banking-persistence-health-check `

    --region $Region

```



Check the EventBridge schedule:



```powershell

aws events list-rules `

    --name-prefix banking-persistence-health-check `

    --region $Region

```



Check the dead-letter queue:



```powershell

aws sqs list-queues `

    --region $Region

```



Check the CloudWatch log group:



```powershell

aws logs describe-log-groups `

    --log-group-name-prefix /aws/lambda/banking-persistence-health-check `

    --region $Region

```



## 11. Monitor health-check executions



Review Lambda logs:



```powershell

aws logs tail /aws/lambda/banking-persistence-health-check `

    --since 1h `

    --follow `

    --region $Region

```



Review Lambda metrics in CloudWatch, especially:



- Invocations

- Errors

- Duration

- Throttles



Review the SQS dead-letter queue for failed scheduled events.



Health-check reports are written to the configured S3 recovery document

prefix under `persistence-health-checks/`.



A report status of `CLEAN` means no inconsistencies were detected during

that reconciliation run. `ISSUES_FOUND` means inconsistencies were found.

A failed execution should be investigated rather than treated as clean.



## 12. Troubleshooting



| Symptom | Investigation |

|---|---|

| Lambda cannot start | Inspect CloudWatch logs and container image configuration |

| Access denied for DynamoDB | Check Lambda execution-role Scan permissions and table names |

| Access denied for S3 | Check bucket policy, execution-role permissions, and report prefix |

| Missing S3 documents | Verify the configured recovery prefix and document IDs |

| EventBridge invocation fails | Check Lambda resource permission and EventBridge target configuration |

| Messages appear in DLQ | Inspect failed event details and Lambda logs |

| Lambda timeout | Review reconciliation duration, table size, and configured timeout |

| ECR image cannot be pulled | Confirm image URI, Region, and Lambda execution-role ECR permissions |



Do not manually delete workflow or repair documents to clear reconciliation

warnings. Investigate the mismatch and use an approved recovery procedure.




## 13. Security considerations



- Use a dedicated Lambda execution role with least-privilege permissions.

- Restrict DynamoDB access to the two required tables.

- Restrict S3 access to the recovery document and health-check report prefixes.

- Do not hardcode AWS credentials, access keys, or secrets in source code.

- Use the Lambda execution role for AWS API authentication.

- Enable encryption for S3 objects, DynamoDB tables, and SQS messages.

- Protect CloudWatch logs and health-check reports because they may contain operational metadata.

- Keep the Lambda container dependencies updated and scan images for vulnerabilities.

- Do not expose internal workflow identifiers or sensitive recovery metadata unnecessarily.



## 14. Rollback procedure



If the deployment causes operational problems:



1\. Disable the EventBridge schedule to stop further scheduled invocations.

2\. Inspect the latest Lambda logs and failed events.

3\. Identify whether the issue is configuration, permissions, image compatibility, or application code.

4\. Restore the previously approved Lambda image tag or digest if a new image caused the problem.

5\. Redeploy the corrected CloudFormation template.

6\. Re-enable the schedule only after verification.



To disable the schedule, first identify its exact rule name:



```powershell

aws events list-rules `

    --name-prefix banking-persistence-health-check `

    --region $Region

```



Then disable the identified rule:



```powershell

aws events disable-rule `

    --name "<YOUR_EVENTBRIDGE_RULE_NAME>" `

    --region $Region

```



## 15. Production hardening checklist



Before treating this integration as production-ready:



- \[ ] Deploy and test in a non-production AWS account or environment.

- \[ ] Verify IAM permissions with the deployed Lambda execution role.

- \[ ] Confirm S3 and DynamoDB encryption and retention policies.

- \[ ] Test scheduled invocation and manual invocation.

- \[ ] Test Lambda timeout, retry, and DLQ behavior.

- \[ ] Confirm reports are persisted successfully in S3.

- \[ ] Test reconciliation against known orphaned and missing document scenarios.

- \[ ] Configure alarms for Lambda errors, throttles, and DLQ messages.

- \[ ] Document operational ownership and incident escalation.

- \[ ] Review costs and retention settings.



## 16. Current validation evidence



The following checks were completed locally:



- Lambda Docker image built successfully.

- Container dependency imports verified.

- Lambda handler import verified inside the container.

- CloudFormation template passed local cfn-lint validation.

- Python compilation passed.

- Ruff checks passed.

- Project unit tests passed.



These checks do not establish that AWS resources have been deployed or that

the scheduled health check has run against live AWS services.



## 17. Related project files



- Lambda handler: `src/monitoring/persistence_health_check_lambda.py`

- Health-check service: `src/monitoring/persistence_health_check.py`

- Report builder: `src/storage/persistence_reconciliation_report.py`

- Reconciliation service: `src/storage/persistence_reconciliation.py`

- Lambda Dockerfile: `aws/lambda/persistence-health-check/Dockerfile`

- Lambda dependencies: `aws/lambda/persistence-health-check/requirements.txt`

- CloudFormation template: `aws/cloudformation/persistence_health_check.yaml`



---



End of runbook.
