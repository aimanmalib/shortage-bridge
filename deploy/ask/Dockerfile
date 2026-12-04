# "Ask it live" service (deploy/ask/, config/ask.toml). The build context is a staged copy that deploy/ask/deploy.sh makes
# from `git archive HEAD`: the agent, the oracle, the config, both plant systems, the live update's patch and the server
# Synapse wrote for it. No .env, no state, no key: the key reaches the container at run time only.
FROM python:3.12-slim
# git applies the live update's patch to a run's temporary copy (eval/replay.py); ss (iproute2) is how scripts/apps.py
# finds the process that listens on a plant's port.
RUN apt-get update && apt-get install -y --no-install-recommends git iproute2 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 SYNAPSE_TELEMETRY=0 HOME=/tmp
USER 1000:1000
HEALTHCHECK --interval=30s --timeout=6s --start-period=10s --retries=3 CMD ["python", "-m", "deploy.ask", "--health"]
CMD ["python", "-m", "deploy.ask"]
