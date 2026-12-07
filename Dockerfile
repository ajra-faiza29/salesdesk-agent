# Small, non-root image for ECS Fargate (or any container runtime).
# Socket Mode opens an outbound WebSocket to Slack, so no inbound port or load balancer is needed.
FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    OUTPUT_DIR=/app/output

WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install ".[bedrock,otel]" \
 && useradd --create-home --uid 10001 app \
 && mkdir -p /app/output && chown app /app/output

USER app
# The agent spawns the MCP tool server as a child process over stdio.
CMD ["salesdesk-slack"]
