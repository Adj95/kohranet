# AWS Lambda container image for KohraNet (nowcast job + API share one image).
FROM public.ecr.aws/lambda/python:3.12

# LightGBM needs the OpenMP runtime.
RUN dnf install -y libgomp && dnf clean all

COPY requirements-lambda.txt ${LAMBDA_TASK_ROOT}/
RUN pip install --no-cache-dir -r ${LAMBDA_TASK_ROOT}/requirements-lambda.txt

COPY kohranet ${LAMBDA_TASK_ROOT}/kohranet
COPY models ${LAMBDA_TASK_ROOT}/models
ENV MODEL_DIR=${LAMBDA_TASK_ROOT}/models

CMD ["kohranet.lambdas.nowcast_handler"]
