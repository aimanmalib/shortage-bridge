# Contributing

Thanks for helping. Shortage Bridge is a small demo of an agent that works across two systems, so changes are judged by
one question: does the agent still answer from live tool calls, with evidence, without being able to change stock?

## Set up

Python 3.12. Node.js 20 or newer only if you want to regenerate the MCP servers with Synapse CLI.

```sh
python3.12 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m pytest tests -q   # no network, no model call
cp .env.example .env                  # then add your own ANTHROPIC_API_KEY
demo/run.sh --no-build                # seed, start both plants, ask Q1, score it
```

## Before you open a pull request

- Run the tests. Unit tests use fake clients and never call the network or a model.
- The plant sources under `systems/` are frozen "existing software". A change there must update
  `tests/baseline_sha256.txt` in the same commit and say why.
- Generated files (`synapse_auto_server.py`, `.synapse/`) are regenerated with `scripts/build_servers.sh`, never edited by
  hand.
- Values that someone may want to change (ports, endpoints, model, evaluation size, spending cap, prompt) live in
  `config/` or `eval/questions.toml`, not in code. The frozen questions change only with a new version number and a
  reason in `docs/02-DECISIONS.md`.
- Nothing that releases, deletes, adjusts or administers may become a tool. Put such endpoints under `not_exposed` in
  `config/endpoints.toml`.
- Data stays fictional: no real company, part number or customer.
- One topic per pull request; describe how you tested it.

## Reporting security issues

Please don't open a public issue. Use
[private vulnerability reporting](https://github.com/aimanmalib/shortage-bridge/security/advisories/new).

By contributing you agree that your contribution is licensed under the [MIT License](LICENSE) and that you follow the
[Code of Conduct](CODE_OF_CONDUCT.md).
