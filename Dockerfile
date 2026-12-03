FROM node:24-slim AS web
WORKDIR /src
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.11-slim
RUN apt-get update && apt-get install -y --no-install-recommends libcairo2 && useradd --create-home app
WORKDIR /app
COPY backend/requirements.txt backend/
RUN pip install --no-cache-dir -r backend/requirements.txt
COPY backend/ backend/
COPY --from=web /src/dist frontend/dist
RUN mkdir storage && chown app storage
USER app
WORKDIR /app/backend
ENV APP_ENV=production PYTHONUNBUFFERED=1 PORT=8000
EXPOSE 8000
# One process on purpose: rate limits and the task worker live inside it. Add Redis before adding workers.
CMD ["sh", "-c", "alembic upgrade head && exec gunicorn app.wsgi:app --bind 0.0.0.0:$PORT --workers 1 --threads 8 --timeout 120"]
