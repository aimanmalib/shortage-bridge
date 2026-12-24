# "Ask it live" service (deploy/ask/, config/ask.toml). The build context is a staged copy that deploy/ask/deploy.sh makes
# from `git archive HEAD`: the agent, the oracle, the config, both plant systems, the live update's patch and the server
# Synapse wrote for it. No .env, no state, no key: the key reaches the container at run time only.
# Synapse CLI (the version the repository's servers were built with) for the live update a visitor can run on the page
# (config/ask.toml [live_update]); only Node's binary and the CLI's own folder are copied, not npm or the Node image.
FROM node:22-bookworm-slim AS synapse
# The CLI's tree-sitter parsers compile on install; the compiler stays in this stage.
RUN apt-get update && apt-get install -y --no-install-recommends python3 make g++ && rm -rf /var/lib/apt/lists/*
RUN npm install -g --no-fund --no-audit @2ndbrainlabs-ai/synapse-cli@0.1.9 && npm cache clean --force

FROM python:3.12-slim
# git applies the live update's patch to a run's temporary copy (eval/replay.py); ss (iproute2) is how scripts/apps.py
# finds the process that listens on a plant's port.
RUN apt-get update && apt-get install -y --no-install-recommends git iproute2 && rm -rf /var/lib/apt/lists/*
COPY --from=synapse /usr/local/bin/node /usr/local/bin/node
COPY --from=synapse /usr/local/lib/node_modules/@2ndbrainlabs-ai/synapse-cli /usr/local/lib/node_modules/@2ndbrainlabs-ai/synapse-cli
RUN ln -s ../lib/node_modules/@2ndbrainlabs-ai/synapse-cli/dist/index.js /usr/local/bin/synapse && synapse --version
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 SYNAPSE_TELEMETRY=0 HOME=/tmp
USER 1000:1000
# Cheap probe (house health policy): standard library only, no app import; see deploy/ask/health.py.
HEALTHCHECK --interval=120s --timeout=6s --start-period=30s --start-interval=2s --retries=3 CMD ["python", "-m", "deploy.ask.health"]
CMD ["python", "-m", "deploy.ask"]
