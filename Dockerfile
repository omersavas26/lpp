ARG WITH_NODE=0
FROM node:26-trixie-slim AS node

FROM python:3.14-slim AS base-0
# Python 3.14: kokoro-onnx (WITH_LOCAL=1) does not support 3.15 yet.
RUN apt-get update && apt-get upgrade -y && rm -rf /var/lib/apt/lists/*

# stdio MCP servers run inside this container. uvx (Python tools) is always there; WITH_NODE=1 adds Node/npx.
FROM base-0 AS base-1
RUN apt-get update && apt-get install -y --no-install-recommends libatomic1 && rm -rf /var/lib/apt/lists/*
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
 && ln -s ../lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx \
 && npm install -g --no-fund --no-audit npm@12.2.3

FROM base-${WITH_NODE}
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 EP_HOST=0.0.0.0 EP_PORT=7860 EP_DATA_DIR=/data EP_NO_KEYRING=1
WORKDIR /app
COPY requirements-docker.txt requirements.txt ./
# WITH_LOCAL=1 adds the CPU speech models (faster-whisper, kokoro, piper, edge-tts): bigger image, no API needed.
ARG WITH_LOCAL=0
RUN if [ "$WITH_LOCAL" = "1" ]; then pip install --no-cache-dir -r requirements.txt; else pip install --no-cache-dir -r requirements-docker.txt; fi
RUN pip install --no-cache-dir uv
COPY server ./server
COPY web ./web
COPY docker/seed_settings.py ./docker/seed_settings.py
VOLUME /data
EXPOSE 7860
# / is the static UI (no token needed); /api now requires LPP_API_TOKEN
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request as u;u.urlopen('http://127.0.0.1:7860/',timeout=4)"
CMD ["sh", "-c", "python docker/seed_settings.py && exec python -m server"]
