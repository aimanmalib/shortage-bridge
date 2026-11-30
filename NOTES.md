# Notes

Short notes for anyone reading or judging this entry. Longer reasoning is in [`docs/02-DECISIONS.md`](docs/02-DECISIONS.md).

## What is real and what is made up

- Real: the two running web apps, the MCP servers Synapse generated from them, the agent's calls to Anthropic's API, the
  traces in `runs/`, and every number they contain.
- Made up: the company, both plants, every part number, item code, lot, bin, work order and quantity. The scenario is
  inspired by 2nd Brain Labs' post "The Part Was on a Shelf the Whole Time"; nothing in the data comes from it.

## Things that surprised us while building

- Synapse CLI 0.1.9 found every Flask route in plant B, but the generated tools kept Flask's `<code>` in the URL as text,
  so the agent could not pass an item code. Plant B moved to FastAPI with deliberately different conventions (D8).
- On a local rebuild Synapse writes `synapse_auto_server_2.py` next to the existing server. The client always launches
  the same path, so `scripts/build_servers.py` moves the new file into place (D11).
- The first live Q1 run had the right numbers and no evidence: the model could not see the tool call ids. Each tool
  result now starts with its call id (D9).
- `--discover` in `--local` mode did add the new quality-holds tool, so the fallback written in the plan (rebuilding with
  an explicit endpoint list) was not needed.

## Scenario time

Every question fixes "now" at Monday 7 December 2026, 14:00 (+08:00), so runs can be repeated and compared with the oracle
to the minute.
