FROM python:3.12-slim

WORKDIR /app
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*
COPY requirements*.txt constraints.txt ./
RUN pip install --no-cache-dir -r requirements-cloud.txt
RUN pip install --no-cache-dir -r requirements-skip-trace.txt
# Voice is optional. If it can't install, text chat still deploys and the bots say voice is off.
RUN pip install --no-cache-dir -r requirements-voice.txt \
    || echo "WARNING: the voice add-on didn't install. Text chat works; Discord voice is off."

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
COPY scripts/run_schedule_now.py scripts/verify_setup.py ./scripts/

ENV PYTHONUNBUFFERED=1
ENV AGENTS_DIR=agents
ENV MEMORY_BUS=0
ENV PYTHONPATH=/app:/app/clients

# Stops the build when a package Fly needs won't load, instead of finding out after the deploy.
RUN python scripts/verify_setup.py --image

RUN useradd -m -u 1000 agent && chown -R agent:agent /app
USER agent

CMD ["./start.sh", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080"]
