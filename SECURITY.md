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
- A tool argument that becomes part of a URL path must be a plain identifier (letters, digits, `.`, `_`, `~`, `-`).
  The generated servers do not encode it, so without this check `../admin/audit-log` as a part number reached plant
  A's admin log. The client refuses such a value before the server is called; tests cover it.
- A draft needs a person to release it in plant A's ERP, outside the agent.

## Keys and data

- The Anthropic API key is read from the environment or a local `.env` file, which git ignores. It is never written to
  `runs/` or printed.
- Synapse CLI telemetry is switched off in every script (`SYNAPSE_TELEMETRY=0`).
- Every plant, part, lot and number in this repository is fictional.
- The plant apps listen on `127.0.0.1` only and have no authentication. They are sample systems for a demo; don't expose
  them to a network.

## The hosted Ask it live page

- <https://shortage-bridge.sasateguh.com/ask> runs the agent on the author's key, so it is limited: the numbers are in
  `config/ask.toml` (per visitor, per day, and a total spend). The key is handed to the container when it starts; it is
  not in the image or the repository, and no response contains it.
- Every question runs in a temporary copy of both plants that is deleted afterwards. The only write the agent can make
  is a draft transfer request inside that copy.
- A visitor is counted by a salted hash of their address. The question and the run's trace are kept for the hours set
  in `config/ask.toml`, then deleted. Don't put personal data in a question.
- The API accepts a question only as a small JSON body sent by the site's own page, so another site cannot make a
  visitor's browser ask one. The plant apps are started without the key in their environment.

## Supported versions

Only the latest commit on `main`.
