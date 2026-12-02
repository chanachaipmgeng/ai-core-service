# Gateway (:8088). Runs as a non-root user.
FROM python:3.12-slim

ARG APP_UID=10001
ARG APP_GID=10001
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# Same UID/GID as the GPU images, so shared volumes (/models, /data/registry) match.
RUN groupadd --gid ${APP_GID} app \
    && useradd --uid ${APP_UID} --gid ${APP_GID} --home-dir /home/app --create-home --shell /usr/sbin/nologin app

WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY apps/gateway /app/apps/gateway
COPY libs /app/libs
COPY contracts /app/contracts
COPY .env.example /app/.env.example

ENV PYTHONPATH=/app/apps/gateway:/app/libs
ENV HOST=0.0.0.0
ENV PORT=8088

USER ${APP_UID}:${APP_GID}

EXPOSE 8088

HEALTHCHECK --interval=15s --timeout=5s --start-period=30s --retries=5 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8088/health', timeout=4)" || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8088"]
