FROM docker:29.9.2-cli@sha256:5e6baf67325a79f64ed3bed6863954d5e05d0f3d4e57cbdb14809346814bbfdb AS docker-cli

FROM python:3.12-slim-bookworm@sha256:935c3c5b12357a7e10caa9c1e6ca5692344d97cf229832ef584be2cec9fc03df

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/app/.venv \
    PYTHONDONTWRITEBYTECODE=1 \
    HOME=/tmp \
    PATH="/app/.venv/bin:${PATH}" \
    DEVFORGE_DATA_DIR=/data

WORKDIR /app
RUN apt-get update \
    && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir uv==0.12.19
COPY --from=docker-cli /usr/local/bin/docker /usr/local/bin/docker
RUN docker --version
COPY infra/openhands/pyproject.toml infra/openhands/uv.lock /app/openhands/
RUN uv sync --frozen --no-dev --no-install-project --project /app/openhands

COPY backend/devforge_api /app/backend/devforge_api
COPY infra/__init__.py /app/infra/__init__.py
COPY infra/openhands /app/infra/openhands

WORKDIR /app
CMD ["python", "-m", "infra.openhands.worker", "--poll-seconds", "1"]
