FROM public.ecr.aws/lambda/python:3.12

COPY pyproject.toml README.md ./
COPY src/ ./src/
COPY fixtures/ ./fixtures/

RUN pip install --no-cache-dir .

CMD ["nyayabridge.lambda_handler.handler"]
