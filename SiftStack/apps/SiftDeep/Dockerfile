FROM node:22-bookworm-slim AS web
WORKDIR /build
COPY package*.json ./
RUN npm ci
COPY web web
COPY tsconfig.json vite.config.ts ./
RUN npm run build

FROM python:3.14-slim
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY api.py record_filters.py queue_store.py ./
COPY --from=web /build/dist ./dist
EXPOSE 8080
CMD ["python", "-m", "uvicorn", "api:app", "--host", "0.0.0.0", "--port", "8080", "--workers", "1"]
