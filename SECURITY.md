# Security

## Reporting a vulnerability

Please use [GitHub private vulnerability reporting](https://github.com/aimanmalib/shortage-bridge/security/advisories/new).
It reaches only the maintainer. Don't open a public issue for a security problem.

## What the agent can and cannot do

- It can read through the endpoints listed under `exposed` in `config/endpoints.toml` and create a **draft** transfer
  request (status `draft`).
- It cannot release a transfer, adjust stock, delete anything or reach an admin endpoint. Those endpoints are never given
  to Synapse, so they do not exist as tools. This is enforced by the build input and checked by tests, not only asked for
  in the prompt.
- A draft needs a person to release it in plant A's ERP, outside the agent.

## Keys and data

- The Anthropic API key is read from the environment or a local `.env` file, which git ignores. It is never written to
  `runs/` or printed.
- Synapse CLI telemetry is switched off in every script (`SYNAPSE_TELEMETRY=0`).
- Every plant, part, lot and number in this repository is fictional.
- The plant apps listen on `127.0.0.1` only and have no authentication. They are sample systems for a demo; don't expose
  them to a network.

## Supported versions

Only the latest commit on `main`.
