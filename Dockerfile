FROM node:24-bookworm-slim AS client
WORKDIR /client
COPY web/package*.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

FROM ghcr.io/astral-sh/uv:0.12.20 AS uv
FROM python:3.12-slim-bookworm
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_PYTHON_DOWNLOADS=never PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY pyproject.toml uv.lock ./
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/* \
    && uv sync --frozen --no-dev && useradd -r -u 10001 -m pulsar && mkdir data && chown pulsar data
COPY pids/ pids/
COPY --from=client /client/dist/ web/dist/
USER pulsar
EXPOSE 8765
CMD ["/app/.venv/bin/python","-m","pids","serve","--container"]
