# syntax=docker/dockerfile:1
FROM python:3.12-slim

WORKDIR /app

# Install deps first for better layer caching
COPY backend/requirements.txt /app/backend/requirements.txt
RUN pip install --no-cache-dir -r /app/backend/requirements.txt

# App + fixture data (no secrets; .env is mounted / injected at runtime)
COPY backend /app/backend
COPY data /app/data

WORKDIR /app/backend
ENV PYTHONUNBUFFERED=1 \
    WRAPPED_DB_PATH=/app/var/wrapped.db

RUN mkdir -p /app/var \
    && chmod +x /app/backend/docker-entrypoint.sh

EXPOSE 8000

ENTRYPOINT ["/app/backend/docker-entrypoint.sh"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
