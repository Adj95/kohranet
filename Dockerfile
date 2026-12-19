# AWS Lambda container image for KohraNet (nowcast job + API share one image).
# Base: AWS's official Lambda Python 3.12 image (also published as public.ecr.aws/lambda/python:3.12).
FROM amazon/aws-lambda-python:3.12

# Optional build-time CA bundle (--secret id=ca,src=...) for builds behind a TLS-inspecting proxy.
# It is only mounted during the RUN step and never stored in the image.

# LightGBM needs the OpenMP runtime (libgomp), which the Lambda base image lacks. Take the
# manylinux2014 (glibc 2.17) build that scikit-learn's wheel vendors, so the image builds without
# reaching the Amazon Linux package repos.
COPY requirements-lambda.txt ${LAMBDA_TASK_ROOT}/
RUN --mount=type=secret,id=ca,required=false \
    set -eux; \
    if [ -s /run/secrets/ca ]; then export PIP_CERT=/run/secrets/ca; fi; \
    pip install --no-cache-dir -r ${LAMBDA_TASK_ROOT}/requirements-lambda.txt; \
    pip download --no-cache-dir --no-deps --only-binary=:all: "scikit-learn==1.7.2" -d /tmp/skl; \
    python -c "import zipfile,glob,re; z=zipfile.ZipFile(glob.glob('/tmp/skl/*.whl')[0]); n=[x for x in z.namelist() if re.search(r'libs/libgomp-.*\.so', x)][0]; open('/usr/lib64/libgomp.so.1','wb').write(z.read(n))"; \
    rm -rf /tmp/skl; \
    python -c "import lightgbm, pandas, strands; print('deps ok', lightgbm.__version__)"

COPY kohranet ${LAMBDA_TASK_ROOT}/kohranet
COPY models ${LAMBDA_TASK_ROOT}/models
ENV MODEL_DIR=${LAMBDA_TASK_ROOT}/models

CMD ["kohranet.lambdas.nowcast_handler"]
