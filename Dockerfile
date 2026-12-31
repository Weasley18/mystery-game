FROM node:22-alpine AS frontend

WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Free voice models, in their own layer so code changes do not download them again.
# Build with LOCAL_VOICES=0 for a small image: the game then uses Azure (if a key
# is set) or the player's browser voice.
ARG LOCAL_VOICES=1
ENV VOICE_MODELS_DIR=/opt/voice-models
COPY app/voice/paths.py app/voice/setup.py ./voice-setup/
RUN if [ "$LOCAL_VOICES" = "1" ]; then \
      mkdir -p /tmp/get/app/voice && touch /tmp/get/app/__init__.py /tmp/get/app/voice/__init__.py \
      && cp voice-setup/*.py /tmp/get/app/voice/ \
      && cd /tmp/get && python -m app.voice.setup; \
    fi; rm -rf /tmp/get /app/voice-setup

COPY app ./app
COPY content ./content
COPY --from=frontend /web/dist ./frontend/dist

ENV PYTHONUNBUFFERED=1 \
    CHECKPOINT_DB=/data/checkpoints.db \
    REDIS_URL=redis://redis:6379/0 \
    FRONTEND_DIST=/app/frontend/dist

RUN mkdir -p /data

EXPOSE 8000

CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
