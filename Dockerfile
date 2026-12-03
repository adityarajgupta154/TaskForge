# Standardized Linux container for running the TaskForge Harbor-compliant pipeline + Harbor 0.25.x CLI
FROM python:3.12-slim

WORKDIR /workspace

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/workspace/backend \
    TZ=UTC \
    PYTHONHASHSEED=42

RUN apt-get update && apt-get install -y --no-install-recommends \
    git \
    docker.io \
    && rm -rf /var/lib/apt/lists/*

COPY backend/requirements.txt /workspace/backend/requirements.txt
RUN pip install --no-cache-dir -r /workspace/backend/requirements.txt \
    && pip install --no-cache-dir harbor==0.25.0

COPY backend /workspace/backend

WORKDIR /workspace/backend
ENTRYPOINT ["python", "-m", "taskforge"]
CMD ["--help"]
