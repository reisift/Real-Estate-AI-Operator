FROM python:3.12-slim

WORKDIR /app
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY start.sh ./
RUN chmod +x start.sh
COPY app/ ./app/
COPY agents/ ./agents/
COPY TEAM.md ./
COPY channels.yaml ./
COPY brain/ ./brain/
COPY reference/ ./reference/
COPY Skills/ ./Skills/
COPY playbooks/*.md ./playbooks/
COPY clients/ ./clients/
COPY supabase/ ./supabase/
COPY scripts/run_schedule_now.py ./scripts/

ENV PYTHONUNBUFFERED=1
ENV AGENTS_DIR=agents
ENV MEMORY_BUS=0
ENV PYTHONPATH=/app:/app/clients

RUN useradd -m -u 1000 agent && chown -R agent:agent /app
USER agent

CMD ["./start.sh", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080"]
