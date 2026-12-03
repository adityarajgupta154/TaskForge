FROM node:20-slim

ENV TZ=UTC \
    NODE_ENV=test \
    TASKFORGE_SEED=42 \
    NODE_PATH=/opt/sandbox_node/node_modules \
    PATH=/opt/sandbox_node/node_modules/.bin:$PATH

RUN apt-get update && apt-get install -y --no-install-recommends \
    git \
    && rm -rf /var/lib/apt/lists/*

RUN mkdir -p /opt/sandbox_node && cd /opt/sandbox_node \
    && npm init -y >/dev/null 2>&1 \
    && npm install --no-audit --no-fund \
        express@4.21.1 \
        typescript@5.6.3 \
        ts-jest@29.2.5 \
        jest@29.7.0 \
        supertest@7.0.0 \
        @types/express@4.17.21 \
        @types/jest@29.5.14 \
        @types/node@20.17.6 \
        @types/supertest@6.0.2

RUN useradd -m -u 10001 -s /bin/sh sandboxuser \
    && mkdir -p /workspace \
    && chown -R sandboxuser:sandboxuser /workspace

USER sandboxuser
WORKDIR /workspace
