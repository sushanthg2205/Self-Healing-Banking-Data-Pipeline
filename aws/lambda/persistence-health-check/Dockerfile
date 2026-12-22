FROM public.ecr.aws/lambda/python:3.11

WORKDIR ${LAMBDA_TASK_ROOT}

COPY aws/lambda/persistence-health-check/requirements.txt .

RUN pip install --no-cache-dir -r requirements.txt

COPY config/ ${LAMBDA_TASK_ROOT}/config/
COPY src/ ${LAMBDA_TASK_ROOT}/src/

ENV APP_ENV=aws

CMD ["src.monitoring.persistence_health_check_lambda.lambda_handler"]
