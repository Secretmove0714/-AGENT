FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
RUN groupadd --system cargo \
    && useradd --system --gid cargo --home-dir /app --shell /usr/sbin/nologin cargo \
    && mkdir -p /app/data /app/avatars \
    && chown -R cargo:cargo /app

USER cargo
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health/live', timeout=3)"

CMD ["uvicorn", "cargo_agent_lc.app:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
