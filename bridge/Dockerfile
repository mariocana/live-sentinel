# Il bridge su Railway (Root Directory: bridge). Variabili: BRIDGE_TOKEN_VPS, BRIDGE_TOKEN_MAC; un volume su /data.
FROM python:3.13-slim
COPY --from=ghcr.io/astral-sh/uv:0.13.10 /uv /usr/local/bin/uv
WORKDIR /app
ENV PYTHONUNBUFFERED=1 UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy BRIDGE_DATA=/data
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev
COPY bridge.py ./
CMD ["sh", "-c", "exec .venv/bin/uvicorn bridge:app --host 0.0.0.0 --port ${PORT:-8080} --proxy-headers"]
