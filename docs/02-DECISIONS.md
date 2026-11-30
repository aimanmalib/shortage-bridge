# Decisions

Short records of the choices made while building Shortage Bridge. Newest last. Each entry says what was decided, why, and
how to undo it.

## D1: Name: "Shortage Bridge" (30 Nov 2026)

The working name "Shelf Finder" clashes with at least five existing GitHub repositories named ShelfFinder. Candidates checked on
30 Nov 2026 (GitHub repository names, PyPI, npm, web search): Shelf Scout (4 same-name repos), Stock Bridge (4), Shelf Bridge (4),
Plant Bridge (1), Part Bridge (0 exact, 46 near). **Shortage Bridge** had 0 GitHub repositories, a 404 on PyPI and npm, and no
product in web search. The same name is used for the repository, README, video and viewer.
Undo: rename in one commit before submission.

## D2: Internal working notes stay outside the repository

The repository will be made public for judging. The requirements document and Malay working notes are internal, so they are
ignored by git (`docs/PRD.md`, `NEXT.md`) or kept outside the repository. Only English documents meant for judges are tracked.

## D3: Decisions are written in English

This file and `NOTES.md` are for judges and are written in English. Malay appears only in the viewer's locale file and in the
short Malay summary at the end of the README.

## D4: Python 3.12, a local virtual environment and pinned direct dependencies

The systems, servers, agent and evaluation are Python 3.12 in `.venv`, with direct dependencies pinned in `requirements.txt`
(anthropic, fastapi, Flask, httpx, mcp, pytest, uvicorn). No Docker is used for the systems or the agent. Synapse CLI is a
global npm install under Node 22; its version is recorded here when it is installed.

## D5: Every tunable value lives in `config/`

Ports (`config/ports.toml`, 8710 and 8711, checked free with `ss -ltn`), exposed endpoints (`config/endpoints.toml`), model and
effort (`config/agent.toml`), run counts and the cost cap (`config/eval.toml`, `usd_max = 40`). Code reads these files.
Endpoints that release, delete, adjust or administer are listed only under `not_exposed`, and `tests/test_config.py` fails if
any of them appears anywhere else.

## D6: Plant A ERP data model and the fictional scenario (P1)

Plant A is a FastAPI + SQLite app in `systems/plant-a-erp/` (schema and data in `seed.sql`, built into `state/` by
`scripts/seed.sh`; the database path comes from `config/ports.toml` and the `PLANT_A_DB` variable overrides it so evaluation can
use temporary copies). All parts, codes and companies are invented.

- Plant A counts in each (EA) and spells revisions as a bare letter. Only plant A holds the cross-reference to plant B codes
  (`xref`: external code, box unit, 12 EA per box, revision spelling `REV-{rev}`, and one obsolete code kept as a trap).
- Supersession is one-way and stored as rows (`new_rev` may replace `old_rev`); the API states the rule in words and a test
  fails if any pair exists in both directions.
- Shortage = required minus what the nightly MRP run already allocated to that work order line, so work orders do not compete
  for plant A stock and every shortage can be checked with one SQL query.
- The scenario clock is fixed at 2026-12-07 14:00 +08:00 (frozen with the questions in P5). Six open work orders fall within
  72 hours of it; one closed and one later order sit outside the window as filter traps.
- `POST /transfer-requests` only ever writes `draft`. Release needs an `X-Planner` header and lives on a route that is not
  exposed to the agent, next to `DELETE /work-orders/{wo_id}` and `/admin/*`.
