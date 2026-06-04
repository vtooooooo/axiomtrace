FROM python:3.12-alpine

WORKDIR /app

COPY pyproject.toml .
COPY src/ ./src/

RUN apk add --no-cache gcc musl-dev libffi-dev && \
    pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -e .

EXPOSE 8000

CMD ["uvicorn", "axiomtrace.api.main:app", "--host", "0.0.0.0", "--port", "8000"]