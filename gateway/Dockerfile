FROM python:3.13

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends espeak-ng libespeak-ng1 \
    && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir aiohttp httpx pyttsx3==2.99

COPY agents/ ./agents/
COPY backend/coordination/session_authorization.py ./backend/coordination/session_authorization.py
COPY event_bus/ ./event_bus/
COPY platform_connectors/ ./platform_connectors/
COPY plugin_sdk/ ./plugin_sdk/
COPY gateway/ ./gateway/

ENV PLUGIN_SDK_DIR=/app/plugin_sdk
ENV GATEWAY_PORT=9897

EXPOSE 9897

CMD ["python", "-m", "gateway.main"]
