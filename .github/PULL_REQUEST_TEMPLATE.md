## What and why

## How I tested it

- [ ] `.venv/bin/python -m pytest tests -q`
- [ ] `demo/run.sh` (if this touches the agent, a plant app or a generated server)
- [ ] `demo/live_update.sh` then `demo/reset.sh` (if this touches plant B, the patch or the build scripts)
- [ ] If this changes which endpoints become tools: `config/endpoints.toml` and `docs/ENDPOINTS.md` agree, and nothing that
      releases, deletes, adjusts or administers is exposed
