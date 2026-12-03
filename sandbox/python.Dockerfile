FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TZ=UTC \
    PYTHONHASHSEED=42

RUN apt-get update && apt-get install -y --no-install-recommends \
    git \
    patch \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir \
    fastapi==0.115.6 \
    uvicorn==0.32.1 \
    pydantic==2.10.3 \
    httpx==0.28.1 \
    pytest==8.3.4 \
    pytest-cov==6.0.0 \
    flit_core==3.12.0 \
    tomli-w==1.2.0 \
    mutmut==3.2.2

RUN useradd -m -u 10001 -s /bin/sh sandboxuser \
    && mkdir -p /workspace \
    && chown -R sandboxuser:sandboxuser /workspace

USER sandboxuser
WORKDIR /workspace
