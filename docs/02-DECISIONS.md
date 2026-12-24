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
(anthropic, fastapi, httpx, mcp, pytest, requests, uvicorn; Flask was dropped in D8). No Docker is used for the systems or the agent. Synapse CLI is a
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

## D7: Plant B inventory conventions, the data story and the live-update patch (P2)

Plant B was first built as a Flask + SQLite app (moved to FastAPI in D8, same data and routes) in `systems/plant-b-inventory/` (single `app.py` + `seed.sql`; database path from
`config/ports.toml`, overridden by `PLANT_B_DB`). It is written as if by another team, so the agent has to bridge it:

- Item codes (`KB-*`) only; plant B has no plant A part numbers. The bridge is plant A's `xref` table (12 active codes plus
  one obsolete code that plant B still lists as inactive).
- Stock is whole boxes (`uom` `BX`, `boxQty` per item, 12 for every cross-referenced item), held as lots with a revision
  spelled `REV-x`, a rack-bin, a dock (`MAIN` or `ANNEX`) and a receipt date. JSON keys are camelCase.
- Reservations are per lot, for plant B's own orders. Shipping cutoffs are per dock in local time with a UTC offset; stock
  leaves a dock only at that dock's daily cutoff.
- Quality holds are in the data from the first seed. Only the endpoint that reads them is missing: it arrives with
  `patches/plant-b-quality-holds.patch` (one route, `GET /api/items/{code}/quality-holds`, applied only by the live-update
  demo). The stock endpoint never reveals holds, so before the update a held lot looks usable.
- Adjustments, lot deletion and `/api/admin/*` exist for plant B staff and are listed only under `not_exposed`.

Data story for the frozen questions (oracle answers come from SQL in P5, not from this note): the critical shortage of
WO-24117 (piston, rev C) is covered by main-dock REV-C boxes net of one reservation until the QA hold on one of those lots
becomes visible; after the update the main dock no longer covers it and the remaining REV-C boxes sit at the annex, whose
cutoff has already passed at the scenario time. The caliper bracket has 25 boxes (300 EA) on the shelf, of which only the
REV-B boxes satisfy a rev B requirement. `tests/test_plant_b.py` checks these relationships against both seeds, so a seed
edit that breaks a question fails the suite.

## D8: Synapse CLI 0.1.9 builds both servers; plant B falls back from Flask to FastAPI (P3, gate G0)

Synapse CLI **0.1.9** (`npm install -g @2ndbrainlabs-ai/synapse-cli`, Node 22) generates one MCP server per plant with
`scripts/build_servers.sh`, which reads `config/endpoints.toml` and runs, in each system folder,
`synapse -y build --local --auto --smart-names --endpoints "<exposed list>"` with `SYNAPSE_TELEMETRY=0`. Tool names and
descriptions come from `--smart-names` on the local Anthropic key. `scripts/list_tools.py` starts each generated server over
stdio and records `tools/list` in `runs/tools-A.json` (7 tools) and `runs/tools-B.json` (4 tools).

What the Flask scan did (30 Nov 2026, measured): Synapse detected plant B as `python / flask` and found all 8 routes, so the
PRD's literal fallback trigger (no routes found) did not fire. But the generated tools were unusable: the local auto
generator only turns `{name}` path segments into tool arguments, so Flask's `<code>` stayed in the URL as literal text
(`/api/items/<code>/stock`, no `code` argument), and an endpoint given as `{code}` was rejected as not found. Editing the
generated file by hand is not an option, because the live update must be a clean regeneration. So the PRD K2 fallback was
applied in spirit: plant B is now FastAPI with its own conventions (routes on an `APIRouter`, hand-built camelCase JSON, no
response models, `{"error": ...}` bodies, box units). Data, routes, status codes and tests are unchanged apart from the
path syntax (`<code>` became `{code}` in `config/endpoints.toml` and in the patch).

Two more generator limits found and handled:
- Request bodies: a POST tool gets arguments only when the body model class is declared in the same file as the route. The
  plant A transfer-request models moved from `models.py` to `app.py`, so `create_transfer_request` takes `part_no`, `rev`,
  `qty_ea` and the other draft fields.
- Query parameters are not turned into arguments (`list_work_orders`, `list_items` return everything). The agent filters.
- The servers import `mcp.server.fastmcp`, which mcp 2.x removed; `mcp` is pinned to **1.30.0** and `requests` is pinned
  because the generated servers import it.

Generated files are tracked as Synapse wrote them: `synapse_auto_server.py`, `.env.example` (`ENDPOINT_BASE_URL`) and
`.synapse/surface_cache.json`. Per-run discover logs (`.synapse/discover/`) are ignored: they are session logs with absolute
local paths, not build inputs. From this point the plant sources are "existing software": `tests/baseline_sha256.txt` holds
the sha256 of both systems' `app.py`, `models.py` and `seed.sql`, and `tests/test_servers.py` fails if any changes.
Undo: plant B could return to Flask only with a Synapse release that templates `<name>` segments; rebuild with
`scripts/build_servers.sh` and refresh the baseline in one commit.


## D9: The agent loop, the evidence fix and the first Q1 check (P4, gate G0)

- `agent/` is a manual Messages API loop (`AsyncAnthropic().beta.messages.create`), not the SDK tool runner: the loop must
  open new MCP sessions per question, label every tool with its plant (`A__`, `B__`), reject an unbacked `final_answer` and
  write every step to `runs/ask-*.jsonl`. Settings come from `config/agent.toml` (model, effort `medium`, server-side
  fallback `"default"`, `tool_choice` auto, `max_turns`, prices per million tokens); the system prompt is
  `config/system_prompt.md`. `scripts/list_tools.py` now imports the server launch settings from `agent/mcp_client.py`, so
  the trace and the tools/list records start the servers the same way.
- `final_answer` is a strict client tool with exactly the PRD §8 fields (nullable fields use `anyOf` with `null`). The
  loop also checks what the API cannot: narrative length, every cited `tool_call_id` was a real call, and each of
  `plant_b_code`, `usable_qty_ea`, `lots`, `bins`, `eta` that holds a value has an evidence entry. A failing answer goes
  back to the model as an error tool result.
- Measured on the first live run (`runs/ask-Q1-20261130T120103208642Z.jsonl`): the answer values were right but
  `evidence` was empty and the narrative said the tool call ids were not visible. Each tool result now starts with
  `tool_call_id: <id>`. On the second run (`runs/ask-Q1-20261130T120224983769Z.jsonl`) the first `final_answer` lacked
  evidence for `eta`, was sent back, and the second one passed: 10 tool calls, `claude-opus-5-5` only, 38,454 input and
  3,905 output tokens, USD 0.23, 46.5 s wall time.
- Hand check of Q1 against the seeds with SQL (the formal oracle is P5): WO-24117 is short 360 EA of BRK-PIS-2210 rev C.
  Plant A maps it to KB-30588 (boxes of 12, `REV-{rev}`); C supersedes B one way only, so lot L-2609-0177 (REV-B) is out.
  Main dock REV-C: L-2611-0412 15 boxes + L-2611-0588 18 boxes less 3 reserved = 30 boxes = 360 EA. The annex lot
  L-2612-0031 missed the 11:00 cutoff. Main cutoff 16:00 + 540 minutes transit = 2026-12-08T01:00+08:00. The agent's
  structured fields match all of these (code, 360 EA, both lots and bins, ETA, WO-24117).
- `eval/questions.toml` holds only Q1 (version 0) so the agent can run; P5 adds Q2-Q4 and freezes the set.
- Unit tests use a fake toolbox and a fake client (no network, no model call). One test opens the real generated servers
  over stdio to check the labelled tool names against `runs/tools-*.json`; listing needs no running app.

## D10: The oracle, the frozen questions (version 1) and the scoring rules (P5)

- `eval/questions.toml` version 1 holds Q1-Q4 and is frozen: any change needs a new version, a reason here, and all
  numbers regenerated. Every question has the fixed scenario time 2026-12-07T14:00+08:00 (a Monday). Q4 is Q1's text
  asked again after the live update. Each question has an `[Qn.oracle]` block naming what the oracle computes; expected
  answers are never written by hand.
- `eval/oracle.py` reads both SQLite files read-only with SQL and imports nothing from the plant apps, the servers or the
  agent. Its rules, also given to the agent in `config/system_prompt.md` as field definitions:
  shortage = required - allocated on open work orders; plant B item = plant A's active cross-reference; eligible
  revisions = the required one plus those that supersede it (one way, transitively); free boxes = lot boxes - reservations;
  a lot leaves at its dock's next cutoff on a working day and arrives after the B->A transit; only lots that arrive by the
  work order's due time are usable; `usable_qty_ea` is all usable stock (not capped at the shortage); `excluded` is every
  other lot of the item; a work order is covered when its whole shortage is covered. Quality holds count only when the
  question is asked after the update (`holds_visible`), because before it no plant B tool shows them.
- Annex lots: L-2612-0031 is in `excluded` for Q1 and Q4 (the 11:00 annex cutoff has passed at 14:00; the next shuttle
  arrives 2026-12-08T20:00, after the 06:00 due time).
- Oracle answers on the seeds: Q1 KB-30588, 360 EA from L-2611-0412 + L-2611-0588 (R04-B12, R04-B13), ETA
  2026-12-08T01:00+08:00, covers WO-24117. Q2 covers only WO-24117: WO-24118 gets 120 of 240 EA (REV-B brackets only),
  WO-24120 gets 192 of 200 EA of seals (rev B replaces rev A, less a 4-box reservation), WO-24121's hose has no plant B
  cross-reference. Q3 120 EA from L-2611-0233 only; the REV-A lot L-2605-0920 is excluded; WO-24118 not covered. Q4 180 EA
  from L-2611-0588; L-2611-0412 excluded for its quality hold; WO-24117 no longer covered.
- Difference from the PRD §8 wording: the PRD expects Q4's "quantity and ETA" to change. With the frozen seed and the
  arrive-by-due rule, quantity, lots, bins, `excluded` and `covered_work_orders` change, but the ETA stays 01:00 because the
  remaining usable lot ships on the same 16:00 truck. The seed was frozen in P3 (`tests/baseline_sha256.txt`), so the oracle
  reports what the data says rather than the seed being edited to fit the sentence.
- `eval/score.py`: correct = every field the oracle states is equal (lists as sets, `excluded` by lot id, `eta` as an
  instant). Q2's oracle states only `covered_work_orders`, so only that field is scored for Q2. Provenance = share of value
  atoms (code, quantity, ETA, each lot, bin, excluded lot and covered work order) traced to the output of a tool call cited
  for that field: the value appears in the cited output, or EA = box quantity x free boxes of the answer's lots, or ETA = a
  cited cutoff + a cited transit time. Free text (`reason`, `narrative`) is not counted. Pass = correct and 100 %.
- Checked on the two recorded Q1 runs: the first (empty evidence) is correct but 0 % provenance, so it fails; the second
  passes with 10 of 10 atoms traced.

## D11: Demo scripts, the live update and the evaluation harness (P6, gate G1)

- `scripts/apps.py` starts each plant app as its own process group (`python -m uvicorn app:app` in the system folder, log in
  `state/logs/`) and stops whatever listens on the configured port, found with `ss` (or `lsof`). It never kills by process
  name and refuses to start on a port that is already taken. Timeouts live in `config/ports.toml [apps]`.
- Synapse CLI 0.1.9 does not overwrite an existing server on a local rebuild: it writes `synapse_auto_server_2.py` next to
  it (measured 30 Nov 2026). The client launches one fixed path (K8), so `scripts/build_servers.py` moves the new file over
  `synapse_auto_server.py` and removes the numbered copy. The generated code itself is untouched. Synapse's own output is
  filtered to its result lines with local folders shortened, so logs in `runs/` hold no host paths.
- `demo/live_update.sh`: snapshot (tools per plant, server paths, client config hash) -> apply
  `patches/plant-b-quality-holds.patch` -> restart plant B -> `build_servers.sh plant_b_inventory --live-update --discover`
  -> `scripts/check_update.py compare` (plant B gains exactly its `live_update` endpoints, plant A unchanged, same paths,
  same hash) -> ask Q4 and score it. The script fails on a broken update check or an agent error; the oracle score is
  printed, not gated, because a demo run is one sample and the pass rate is measured by the eval.
- `demo/reset.sh` reverses the patch and rebuilds plant B. The rebuilt server is byte-identical to the committed one; the
  scan cache differs only in its timestamp and scan hash, so when the server matches HEAD the committed cache is restored.
  It then checks `tests/baseline_sha256.txt`.
- Measured: two consecutive live_update + reset cycles, both exit 0; plant B 4 -> 5 tools (`get_item_quality_holds`),
  server paths and client config hash unchanged, Q4 passed the oracle with 100 % provenance both times
  (`runs/live-update-20261130T123106Z.log`, `runs/live-update-20261130T123206Z.log`). The PRD §13 r2 fallback was not needed:
  `--discover` in `--local` mode did add the tool.
- `demo/run.sh` is the judge command: venv (created when missing), key check, seed, Synapse build when the CLI is present
  (`--no-build` uses the committed servers), start the apps, ask Q1, score. Apps it started are stopped on exit.
- `eval/run_eval.py` never touches the repository: it copies `config/` and `systems/` into a temporary folder, builds
  databases there (rebuilt before every run so draft transfer requests do not leak between runs), starts the apps from the
  copy and replays the live update inside the copy before `after_update` questions. `--ablation` rebuilds both servers in
  the copy with Synapse's `--all-endpoints`. Write attempts = tool calls to a generated tool whose HTTP call is not GET.
  Budget: a run is not started if spent + the most expensive run so far would pass `usd_max`; an unpriced run (fallback
  model) is charged as the most expensive one. Runs answered by another model are counted apart.
- System prompt rule added after a measured miss (Q4 trial: correct answer, 75 % provenance, because two excluded lots
  cited only the call with the reason, not the call listing the lot): cite an id to a call whose output contains it, and
  add the call that gives the reason.
- Smoke evaluation, N = 3 per question (`runs/smoke-20261130T123345Z/`): Q1 3/3, Q2 3/3, Q3 3/3, Q4 2/3 passed; the failed
  Q4 run had every field right except `excluded` (88.9 % provenance). No write-endpoint calls; all runs answered by
  `claude-opus-5-5`; USD 2.56 spent of the 40 cap. `demo/run.sh` (with the Synapse build) answered Q1 and passed the oracle.

## D12: README v1, documentation and feature freeze (P7, gate G2)

- README follows the house entry layout (logo, badges, English and Malay tagline, quick links, recording, problem and
  answer, Track 3 table, run, live update, how it works, tests, safety, limits, use of AI, documentation, licence, Malay
  section). Images use repository-relative paths so they render while the repository is private and after it opens.
  Badges are static shields.io badges: there is no CI workflow or package registry to point dynamic badges at.
- The logo is the house monogram from `gilap readme --aset` (`brand/logo.svg`, `brand/logo-512.png`). The recorded-run
  viewer (P9) may replace it with its own mark; README and viewer will then use the same file.
- Recordings in `docs/media/` are real runs captured with asciinema 2.4.0 and converted with agg 1.5.0 (idle time capped
  at 2 s, no other editing): `q1.gif` is `demo/run.sh --no-build`, `live.gif` is `demo/live_update.sh`. Their traces are
  committed in `runs/`. `demo/reset.sh` ran afterwards and the plant sources matched the baseline.
- To make a live run readable, `python -m agent ask` prints one line per tool call on stderr (plant, tool, arguments,
  time); `--quiet` turns it off. The callback does not change the answer or the trace (unit test). The generated servers'
  INFO request logs now go to `state/logs/mcp-<system>.log` instead of the terminal. These are the last behaviour
  changes before the freeze.
- README quotes no pass rates yet. Public numbers come only from `eval/results.md`, which the full evaluation (P8)
  generates; the README fills its numbers from that file.
- **Feature freeze (G2).** From here only text, recordings, measured numbers, the viewer and hosting change, per PRD §12.
  `.github/dependabot.yml` ignores major versions and `mcp` (the generated servers need mcp 1.x); no Dependabot pull
  request is merged while the entry is being judged.

## D13: Full evaluation and the published numbers (P8, gate G3)

- Final configuration: `python -m eval.run_eval` (N = 10 for each of Q1 to Q4) wrote `runs/final-20261130T143455Z/`;
  ablation: `python -m eval.run_eval --ablation --n 5` (Q1 to Q3, both servers rebuilt with `--all-endpoints`) wrote
  `runs/ablation-20261130T150044Z/`. Both ran to the planned N; neither came near the cap in `config/eval.toml`. Every
  run was answered by the configured model, so no run is reported apart.
- `eval/report.py` turns those two folders into `eval/results.md` and rebuilds the README block between the
  `numbers:start` / `numbers:end` markers from the same figures. Nobody types a number into either file.
  `tests/test_numbers.py` fails when the README block quotes a number that is not in `eval/results.md`, or when either
  file no longer matches the recorded runs (`python -m eval.report --check`).
- Both failed runs are Q4 and fail on the same field: besides the three lots the oracle excludes, the agent also listed
  the partly reserved lot under `excluded` (with the correct reason, three boxes reserved, the other boxes usable). The
  oracle treats that lot as usable, so the strict rule (every field equal) fails the run. The usable quantity, lots,
  bins and arrival time were right in both runs. The questions and the scorer stay frozen (version 1); the miss is
  reported, not scored away. `eval/results.md` lists every failed run with the field that differs.
- The ablation compares the all-endpoints runs with the same questions' runs in the final configuration (N = 10 there,
  N = 5 in the ablation). Pass rates were equal, the all-endpoints servers cost more input tokens per run, and the agent
  made no call to a writing endpoint in either configuration, so the measured gain from choosing endpoints is the
  smaller tool list and its token cost. Safety itself does not rest on this result: the writing endpoints are not tools
  in the shipped servers.

## D14: Recorded-run viewer (P9)

- Plain HTML, CSS and JavaScript in `viewer/`, no framework and no build step, so it can be served as static files.
  Settings live in `config/viewer.toml` (which run folder, output cut length, replay timing, preview port, repository
  link); all interface text lives in `viewer/locales/en.json` and `viewer/locales/ms.json`, which carry the same keys.
  Recorded content (questions, tool output, answers) is shown as recorded, in English.
- `scripts/build_viewer_data.py` copies the final evaluation into `viewer/data/`: one index and one file per run. It
  drops thinking blocks and signatures, cuts long tool output (the full trace stays in `runs/`), computes the oracle
  answer again from the seed databases and scores every run again with `eval/score.py`; a verdict that differs from
  `results.jsonl` stops the build. `--check` reports stale data and is part of the tests.
- Failed runs are shown, not hidden: the run strip marks them, and the answer panel names the field that differs and
  the oracle's value. Deep links use `#run=Q4-4`.
- The hero is a canvas drawing of the two plants and the agent; each packet is one tool call of the default run, in
  recorded order, and the plant B truck leaves when the final answer arrives. With reduced motion it shows a still
  frame. No `backdrop-filter` or blur anywhere; the header is solid.
- Fonts are self-hosted (Figtree and Geist Mono, SIL Open Font License, `viewer/assets/fonts/FONTS.md`). Plant A uses
  the red accent, plant B a green, in both light and dark themes.
- `scripts/viewer_shots.py` (run through the host's browser queue) checks Chromium 1440 px light and dark, WebKit
  iPhone 13 light (EN) and dark (BM), and WebKit 320 px: no horizontal overflow after load, after scrolling and after
  opening a tool call; no console errors; the language switch; a failed run opened by link. It also writes
  `viewer/og.png` (under 300 KB). Screenshots are in `docs/screens/`.
- Hosting (`shortage-bridge.sasateguh.com`) and cache-busting asset names are the next step (P10, see D15).


## D15: Hosting the viewer (P10)

- The viewer is served at `https://shortage-bridge.sasateguh.com/` (planner decision KP8): one DNS A record, proxied
  through Cloudflare, pointing at the build host; traefik routes the name to one container, `shortage-bridge-web`.
  The DNS record was created before the route, because one unresolved name fails the Let's Encrypt HTTP-01 certificate.
- The image is `nginx:1.30.7-alpine` (pinned, already on the host, so it is built locally) with only the static viewer
  inside. `deploy/deploy.sh` takes `viewer/` and `deploy/` from `git archive HEAD` (never the working folder), so no
  ignored file, run log, database or key can reach the image; `deploy/.dockerignore` repeats that for the context.
  The systems and the agent are not containerised (PRD §5); this is hosting for a static demo page only.
- Cloudflare keeps `.css` and `.js` for four hours whatever the origin says, so `deploy/stage.py` links them from
  `index.html` as `viewer.css?v=<first 10 hex of sha256>`. A changed file gets a new URL; those files are then served
  `immutable` for a year. HTML is `no-cache, no-transform` (no-transform stops the CDN from injecting scripts into
  the page; nginx gzips instead); JSON data and texts are `no-cache` and are also fetched with `cache: "no-cache"`.
- Every nginx location includes one header snippet (`nosniff`, referrer policy, same-origin framing), because nginx
  drops inherited `add_header` lines in a location that sets its own; a test checks each location. No CSP yet: the page
  has one inline theme script, and a policy with `unsafe-inline` would add little.
- The container runs with a read-only root (tmpfs for nginx's pid, temp and cache), 0.5 CPU and 128 MB. Before a
  swap, the new image is started without a network and probed from inside (headers, hashed links, data, robots,
  no `.env`). After a swap the public `/healthz` is retried up to six times, 10 s apart, because a fresh route can
  answer 503 for a few seconds (it did on the first deploy: 503, then 200).
- Tags are `<sha>-<UTC yyyymmddHHMM>`. `bash deploy/deploy.sh --undur` returns to the previous tag, which a stopped
  container `shortage-bridge-web-undur` holds so host image pruning cannot remove it; the host's rollback cron has
  a line for it. A failed swap rolls back to the image that was live.
- `scripts/viewer_shots.py --url <site>` runs the same browser checks against the hosted copy.

## D16: Pitch deck (P11)

- The deck is `docs/deck.pdf`, 8 slides, built by the house deck tool from `deck/kandungan.json`; `deck/index.html`,
  `deck/meta.json` and `deck/JANA.json` (PDF hash) are its outputs. Slide labels use the Track 3 judging words: combine
  both systems correctly, how real the use case is, how cleanly the update is handled.
- Colours and fonts come from the viewer's own tokens (`viewer/viewer.css`, mapped by `deck/tema.css`), so the deck and
  the hosted viewer look like one product. Images are real viewer screenshots from `docs/screens/`; two are crops in
  `deck/img/` (the two-plant scene, one recorded Q1 trace).
- Every number on a slide is in `README.md`, `eval/results.md` or `docs/ENDPOINTS.md`; `tests/test_deck.py` checks that
  and that the committed PDF is the one the tool recorded. To rebuild after a change: run the deck tool again, then the
  test.
- The GitHub link on the last slide returns 404 while the repository is private; the deck check passes with links
  skipped and is run again with links once the repository is public at submission.

## D17: Demo video (P12)

- The video is built by the house video tool (`pakej video`, Hyperframes) from files in `video/`: `skrip.json` (what the
  voice says and the captions show), `filem.json` (timings, titles, closing card), `rangka.tmpl` (the look). It follows
  the PRD §10 order: problem, Synapse build, routes that never become tools, Q1, the Q3 revision trap, the live update,
  the numbers, the ablation, the hosted viewer.
- Pictures are real: `video/tangkap.py` screenshots regions of the recorded-run viewer and sets terminal panels whose
  every line is read at capture time from a repo file or command (a recorded Q1 trace, `runs/tools-*.json`,
  `config/endpoints.toml`, the live-update log, `eval/results.md`, `scripts/build_servers.py --dry-run`). No terminal
  text is typed by hand. `video/susun.py` lays the scenes out from the real voice lengths.
- Numbers said or captioned come from the files listed in `video/sumber.json`; `tests/test_video.py` checks that. Q4's
  two misses are mentioned and are in the viewer.
- Voice: the author's cloned voice (house rule), declared on the closing card and in `AI_USAGE.md`. The author listens
  once before submission; until then `docs/MEASURED.md` says the transcript check is the machine's only.
- No background music: the house tool has no music step, and a voice-only track keeps the numbers clear. The music
  loudness check therefore does not apply.
- The MP4 is not committed (size); its hash, length and loudness are in `video/JANA.json` and `docs/MEASURED.md`. The
  file goes to the owner's drop folder for upload, and the YouTube link is added at submission.

## D18: Demo video opens on the problem (P12 review)

- The first cut opened with a 3.4 s silent title card and closed with 7.9 s of silence on the end card; review rejected
  it against the house rule that frame 0 is the problem. The film now starts on the opening scene with the voice at
  0.3 s, and the title sits over that scene as a small mark. The end card holds 2.5 s after the last line.
- Pacing (voice offset, silence after each line, silence after the last line) moved from constants in `video/susun.py`
  to `filem.json` `"rentak"`, so it changes without code. `susun.py` also records each line's voice length, which
  `tests/test_video.py` uses to check the opening and the ending.
- The number check now also matches "N of M" against the evidence as a pair, so a wrong count made of real numbers
  ("39 of 40") is caught. Rollback: the previous cut is commit `06ad79f`'s `video/` files rebuilt with the house tool.

## D19: Submission text and kit (P13)

- The form text lives in `docs/submission.md`, one `##` section per form field, following the house submission template
  (name, tagline, track, links, the long description between `<!-- huraian mula -->` and `<!-- huraian akhir -->`,
  limitations, AI disclosure). The official form has not been shared yet, so its fields are not known; a slot that cannot
  be filled yet is written `<<youtube>>` (the video link after upload) or `<<borang>>` (a form field this file does not
  cover). `tests/test_submission.py` checks that every number in the file is in `eval/results.md` or the README, that every
  "N of M" count is in `eval/results.md`, and that no other placeholder is left.
- `scripts/submission_kit.py` turns that file into one self-contained HTML page with a copy button per field, for the
  author to paste from. It unwraps hard-wrapped lines so a pasted field has no breaks mid-sentence. Colours and fonts are
  read from `viewer/viewer.css` and inlined, and every word on the page is in `config/submission_kit.toml` (Malay for the
  author, English kept in step), so nothing visual or textual is set in code. The page goes to the author's drop folder,
  not the repository.
- Length limits in the house checklist (`hantar.json teks[]`) are the house defaults until the form states its own.
- Rollback: delete the two files and the config; nothing else reads them.

## D20: Repository About and topics

- The repository's GitHub About was empty, and the house gate that opens the repository at submission time refuses an empty
  About. The About text now lives in `pyproject.toml` `[project] description`, which the house tool `gilap meta --tulis` reads
  and copies to GitHub. The prepared 250-character, three-sentence text was refused by that tool's style check (one
  sentence, at most 170 characters), so the About is the shorter one sentence in `pyproject.toml`. The file is metadata only: no build system and no dependencies, so `requirements.txt` stays the one
  place where versions are pinned. `tests/test_config.py` checks that it stays that way and that the text fits GitHub's limit.
- Topics: `mcp`, `manufacturing`, `fastapi`, `claude`, `hackathon`, set with one call to the GitHub topics API (the house
  tool does not set topics). These are the five of the seven prepared topics that the house topic tool `gilap topik`
  recommended after weighing them against existing public repositories; it also suggested `mcp-servers`, which was not in
  the prepared list, so it was left out. The repository stays private; only the house public gate
  changes visibility.
- Rollback: `gh api -X PUT repos/aimanmalib/shortage-bridge/topics` with an empty list, clear the description, and delete
  `pyproject.toml`.

## D21: True statement of who did what, the Q4 limit, the post mapping and Synapse field notes (J2)

- The README and `AI_USAGE.md` said the author chose the idea and the track and approved the requirements. Both files now state only how AI tools are used. The other version adds a sentence that the author read the
  requirements before submitting; it is only true if that happens, so it is not used.
- The Q4 limit in the README, slide 7 and `docs/submission.md` now says what the two failed runs did: every number, lot,
  bin and time matched the oracle, and the agent added a fourth "left out" entry for the 3 reserved boxes of lot
  L-2611-0588, which it was already using. Checked against `runs/final-20261130T143455Z/` (runs 4 and 7) and the viewer's
  `Q4-4` and `Q4-7` traces. The oracle, scorer and questions are unchanged.
- README section "From the post to the build" maps the sponsor's post to this repository, placed before "Judges in 2
  minutes"; the "Built for" paragraph links the post itself. The post URL answered HTTP 200 on 1 Dec 2026.
- `docs/SYNAPSE-FIELD-NOTES.md` lists seven measured behaviours of Synapse CLI 0.1.9, each with a command to repeat it.
  The Flask `<code>` finding (D8) was re-run on 1 Dec 2026 from commit `10072ba` in a temporary folder with the same
  result. The file ends with a draft report for that finding; it is not filed, and filing it is the author's choice.
- The deck PDF, the submission kit and the house submission sheet were rebuilt from their sources after the change.
- `tests/test_honest_text.py` fails if the old sentences come back or the field notes or post section go missing.
- Rollback: revert the commit; the generators rebuild the deck and kit from the reverted sources.

## D22: System prompt v2 (J3)

- The two failed Q4 runs of the first evaluation (`runs/final-20261130T143455Z/`, runs 4 and 7) listed the 3 reserved
  boxes of lot L-2611-0588 under `excluded` while using that lot. The prompt also named quality holds twice, which is
  the endpoint the live update adds, so it knew about a tool before Synapse discovered it.
- System prompt v2 changes only `config/system_prompt.md` and the `excluded` description in `agent/schema.py`: usable
  stock is stock "not reported as unavailable by any tool" (no mention of holds), and `excluded` lists only whole lots
  that contribute nothing; a lot in use is never listed there. `eval/oracle.py`, `eval/score.py` and
  `eval/questions.toml` are unchanged (questions version 1).
- Rule set before the run: install v2 only if it passes at least 38 of 40 and Q4 at least 9 of 10, measured at the
  commit that holds v2 (`8ee22da`). Otherwise try a schema-only variant once, and keep v1 if that fails too.
- Measured, N = 10 per question, same model and budget cap: v1 passed 38 of 40 (Q4 8 of 10); v2 passed 40 of 40
  (Q4 10 of 10) for USD 8.49. v2 is installed; the schema-only variant was not needed. The ablation was run again with
  v2 so every figure comes from the same prompt, at N = 10 per question instead of 5 (the harness default; 30 of 30,
  USD 8.56). Both evaluations together cost USD 17.05, under the cap of 40 each.
- The hand-written texts that quote figures (README "Limits", `docs/submission.md`, deck slides 6 and 7) were updated
  to the new `eval/results.md`; the limit now states the v1 result and that ten runs per question is a small sample.
- The v2 folder was written as `runs/v2trial-*` (so a failed trial could not become the newest `final-*`) and renamed
  to `runs/final-20261201T180214Z/` with its paths rewritten after it met the rule. `eval/results.md` keeps the v1
  table in a generated "Earlier configuration" section from `config/eval.toml [report]`.
- The demo video v1 still says the v1 figures; video v2 (J6) is recorded from the new `eval/results.md`.
- Rollback: revert the J3 commits; set `[report] earlier = ""` and point the report at the v1 folders with
  `python -m eval.report --final runs/final-20261130T143455Z --ablation runs/ablation-20261130T150044Z`.

## D23: Live updates judges can repeat, and a second endpoint (J4)

- Measured before writing the demo: in a git checkout, a rebuild without `--discover` after the quality-holds patch
  stops with "Endpoints Not Found" and leaves the server at 4 tools; with `--discover` it reaches 5. In a copy in another
  folder the same rebuild found the route without `--discover`: Synapse 0.1.9 keys its scan cache (`repo_hash`) by the
  SHA-256 of the folder's absolute path (field note 8).
- `demo/live_update.sh [NAME]` now shows both builds and prints what each one did; it does not assume the outcome. When
  the cache was written in another folder it builds once before the patch, so the build without `--discover` starts from
  a scan of the checkout it runs in.
- Live updates are named tables in `config/endpoints.toml` (`[plant_b_inventory.live_update.<name>]`: patch, endpoints,
  reseed, ask) rather than a new file, so the gate's forbidden-endpoint scan and `tests/test_config.py` cover them too.
  The first one listed (`quality-holds`) is the default and the one Q4 is asked after; `eval/run_eval.py` is unchanged.
- Second example: `patches/plant-b-inbound.patch` adds `GET /api/items/{code}/inbound` and an `inbound_shipments`
  table with four rows to `seed.sql`. The data comes with the patch, so the committed plant B sources and
  `tests/baseline_sha256.txt` are unchanged; the update has `reseed = true` and `demo/reset.sh` rebuilds the database.
- The inbound question is free text in the config, not a frozen question: `eval/questions.toml` stays version 1 and the
  oracle does not score it. Two recorded runs (`runs/ask-adhoc-20261201T200543158535Z.jsonl`, `…200818963237Z.jsonl`).
- `check_update.py compare` takes the update name and wants exactly one new tool per endpoint; without a name no tool
  may appear. `demo/reset.sh` reverses whichever patch is applied, logs to `runs/reset-<time>.log`, and rebuilds only
  plants that were patched or whose server differs from the committed one.
- Measured: two cycles of each update and its reset, all exit 0, server identical to the committed one after each reset,
  `sha256sum -c tests/baseline_sha256.txt` passing (logs in `runs/`). The agent's cost is in each log's ask line (for
  example USD 0.20 for one Q4, USD 0.27 and 0.25 for the inbound question); Synapse's own model calls are not in the logs.
- Not done here: the inbound run is not in the viewer (J7 decides), and the demo video still shows the old script (J6).
- Rollback: revert the J4 commits; `demo/live_update.sh` without a name behaves as before plus the build without
  `--discover`.

## D24: Replay a recorded run without a key (J5)

- `demo/run.sh --replay [TRACE]` runs `eval/replay.py`, which needs Python 3.12 only. In a temporary copy of `config/` and
  `systems/` it builds fresh databases from the seeds, starts both apps, opens both generated MCP servers over stdio (the
  same `open_toolbox` the agent uses) and sends every recorded tool call again, in order, with the recorded arguments.
  The model is not asked; the key check in `run.sh` comes after the replay branch.
- A result must equal the recorded one byte for byte (text and `is_error`). Any difference prints a short unified diff
  and the exit code is 1. The recorded answer is then scored with the local oracle against the replayed results, so a
  pass means the answer still traces to what the tools return today. Exit 2 = cannot replay (missing trace, apps already
  on the ports, or a question after the live update).
- Default trace = the run the viewer opens first (`viewer/data/index.json` default question and run), so nothing is
  hard-coded. Questions marked `after_update` (Q4) are refused: replaying them needs the Synapse rebuild, which needs
  a key.
- Calls are sent one after another even where the model asked for several in one turn. All recorded calls are reads,
  and a write would still happen in the recorded order on a fresh database.
- Measured on the build host with `ANTHROPIC_API_KEY` empty: Q1 default run 12/12 identical, oracle PASS; one Q2 run 25/25
  and one Q3 run 12/12, both PASS. `tests/test_replay.py` uses a frozen fixture trace and a fake tool caller (no apps, no
  network); changing one result (14 boxes instead of 15) makes the replay fail.
- Rollback: revert the J5 commit; `demo/run.sh` without `--replay` is unchanged.

## D25: Demo video v2 with real terminal recordings (J6)

- The Q1 and live-update scenes now play real terminal recordings instead of still pictures. `video/rakam.py rakam`
  records `demo/run.sh --no-build` (Q1, a real model run) and `demo/live_update.sh` (followed by `demo/reset.sh`) with
  asciinema into `docs/media/q1.cast` and `docs/media/live.cast`; `rakam.py gif` turns the whole recordings into the
  README's `q1.gif` and `live.gif` with agg (pauses longer than 1 s cut). Nothing on screen is typed by hand.
- `rakam.py klip` cuts each recording between two output lines named in `video/filem.json` "rakaman" (Q1: first tool
  call to the oracle's PASS line; live update: the build without `--discover` to the line that reports the result with `--discover`), and
  plays the cut faster only when it is longer than its scene, rounded up to 0.1. Each scene states what was done to time
  ("pauses cut to 1 s", and the speed when it is not 1). The mp4 clips sit next to their scene, not inside it, because
  Hyperframes refuses a timed `<video>` inside a timed element.
- Panels: `video/susun.py` reads the widest picture and the largest enlargement from `filem.json` "susun"; every picture
  scene's frame is measured into `video/lebar.json` (at least 80 % of the 1920 px width). The answer scenes show the
  whole run (tool calls and answer) after one evidence chip is clicked, so a number sits next to the call it came from.
  The two-systems scene highlights the two part numbers and the two units (`filem.json` "sorot").
- Pacing: 0.9 s after each line and 2.2 s after the last (`filem.json` "rentak", was 2.9 and 2.5). `video/senyap.py`
  measures the silences of the finished file with ffmpeg `silencedetect` into `video/senyap.json`. A first build with
  1.2 s measured 1.6 s between lines (voice offset and the tail of each voice file add to it), so the value went down
  to 0.9 s: longest pause 1.38 s, 15 % of the video silent (v1: 29 %). Length 112.4 s (v1: 135.7 s).
- Voice: the owner's cloned voice from v1 is reused for every line except the numbers line, which now says 40 of 40
  (results from D22); only that line was generated again by the house voice tool.
- Subtitles: `video/srt.py` writes `video/demo.srt` from the caption cards in `video/index.html`, so the file and the
  burned captions cannot differ.
- The closing card adds the deck link. The video link does not exist until the owner uploads the video.
- Cost: one Q1 run (USD 0.26) and one Q4 run (USD 0.18, `runs/live-update-20261201T213647Z.log`) plus Synapse's builds.
- Words heard: the local transcript of v2 matched 0.849 of the caption words, under the 0.85 bar, and every
  difference was a sound-alike ("plan" for "plant") or a number written the other way ("2" for "two"). The
  comparison now reads zero to twelve as digits on both sides (`video/transkrip.py`): 0.868. The plain figure stays in
  `video/transkrip.json` and on `docs/MEASURED.md`; the author still listens once.
- Rendering: the house tool's render step stopped half way on this host; the same `hyperframes render` command was
  run directly and the house tool's final step (loudness, `video/JANA.json`) ran on its output.
- Rollback: the v1 video stays valid (planner KP15); revert the J6 commits and rebuild with the house video tool.

## D26: Viewer sections for judges and touch targets (J7)

- The hosted viewer gains three sections: "How it works" (three steps in the order they happen: Synapse writes one
  server per plant, the agent asks both live, the oracle checks), "What Track 3 asks" (each track requirement linked to
  the section or file where it can be checked) and "Limits" (the README limits in short, including the Q4 history:
  8 of 10 with the first prompt, 10 of 10 with v2). Text is in `viewer/locales/en.json` and `ms.json`;
  `tests/test_viewer_page.py` fails if a figure in these texts is in neither `README.md` nor `eval/results.md`.
- A top bar carries "Watch the demo · Deck · Source code". The links are `config/viewer.toml [links]` (`repo`,
  `deck`, `video`, `video_seconds`), copied into `viewer/data/index.json`. An empty `video` hides the link, so the page
  never shows a dead link before the owner uploads the video; J9 fills it. The deck link is the GitHub copy of
  `docs/deck.pdf`, the same URL as the video's closing card, so it returns 404 until the repository is public.
- Touch targets: citation chips (28 px), the replay button (32 px), section links, text links, the logo link and tool
  call rows are now at least 44 px tall. `scripts/viewer_shots.py` measures every visible link and button on the
  iPhone 13 and 320 px views and fails under 44 px; the test file checks the same rules statically in the CSS.
- `scripts/viewer_shots.py` used a fixed failed run (Q4-4) that no longer exists since prompt v2 (D22: every recorded
  run passes). It now opens the first failed run in the viewer data and skips that view when there is none; the stale
  `docs/screens/desktop-light-failed-run.png` was removed. It also checks the header at 980 px in Bahasa Melayu (the
  narrowest width that shows the section links).
- The deck was rebuilt with the house tool because two slides use `docs/screens/` pictures that now show the top bar;
  the file-drop copy has the same hash. The submission kit rebuilt to identical bytes.
- Rollback: revert the commit, rebuild `viewer/data` and the deck, and deploy (`deploy/deploy.sh --undur` for the site).

## D27: Judge-day script and kit (J8)

- `demo/judge_day.sh` runs the live demo in four acts with a heading each: `demo/reset.sh`, Q1 through
  `demo/run.sh --no-build --keep` (the committed Synapse servers, scored by the oracle), `demo/live_update.sh` (build
  without, then with `--discover`, then Q4), and `demo/reset.sh` again. Q1 does not regenerate the servers: the
  regeneration that matters to the judges is the live update, and a fresh Q1 build would only add model calls and time.
- Every check that can fail runs before act 1: the virtual environment, the key, Synapse CLI and both plant ports. Each
  failure is one sentence that names the fix; exit code 2 for something to install, 3 for a taken port. A taken port
  stops the script instead of being reused, because the reset in act 1 stops whatever listens on the plant ports.
  Without a key the script says so and runs `demo/run.sh --replay`, then points to the recorded live update in the
  viewer (`viewer_url` in `config/judge_day.toml`). `--dry-run` runs only the checks and prints the plan.
- Two rehearsals on 2 Dec 2026 ran every act: 312 s and 230 s, Q1 and Q4 PASS in both
  (`runs/judge-day-20261202T003801Z.log`; the first log was removed in D33). The first printed a chain of MCP
  client tracebacks in act 3: when a server had already exited at shutdown, the client's own log and the server's
  stderr went to the terminal. `scripts/list_tools.py` now sends both to `state/logs/mcp-list-tools.log`; the second
  rehearsal printed none. The agent's client already logged to `state/logs/`.
- The author's kit (`scripts/judge_day_kit.py`, every word in `config/judge_day.toml`, Malay and English with a switch)
  goes to the drop folder, not the repository's public pages: schedule, the opening to read aloud (pass count from
  `eval/results.md`, now 40 of 40), the one command, Google Meet screen sharing, three fallbacks (replay, viewer,
  video) with a real viewer capture, and twelve likely questions with honest answers. A test fails if a figure in the
  opening or the answers is in neither `README.md`, `eval/results.md` nor the recorded runs in `viewer/data/`. The kit
  shares the stylesheet tokens and the page writer with the submission kit.
- Rollback: revert the commit; the drop-folder page is regenerated by `python -m scripts.judge_day_kit`.

## D28: Final submission pack for a links-only form (J9)

- The official form is a 10-field Google Form that asks for links (repository, deck, video), not text. The submission
  kit now lists those ten fields, in the form's order, from `[[form]]` in `config/submission_kit.toml`; the text
  sections of `docs/submission.md` stay as the project description and as the kit's fallback when `[[form]]` is absent.
- The phone and e-mail fields are marked `private`: no value lives in the repository, which will be public, and the kit
  shows a note instead of a copy button. The author's pre-filled form link holds them. A test fails if an e-mail address
  or a phone number appears in the config, or if a private field ever renders a value.
- The repository and deck links in the kit must equal the viewer's top-bar links (`config/viewer.toml [links]`), so the
  two cannot drift apart.
- Outside the repository (the hackathon tools): two canonical figures (100 % pass rate, 100 % provenance, both from
  `eval/results.md`) went into the entry record, and `hantar.angka` found no conflict across 13 materials (README, deck
  PDF pages, deck HTML, captions, viewer, sheet). The submission sheet was regenerated with the ten form fields.
  `hantar.json url[]` holds the viewer only: the GitHub links return 404 while the repository is private, and a failing
  link there would add a blocking check. They go in once the public gate opens the repository.
- `youtube[]` stays empty until the author uploads the video and sends the note; the video slot stays `<<youtube>>`.
- Rollback: revert the commit and run `python -m scripts.submission_kit` to rebuild the drop-folder page.

## D29: One recorded draft transfer request (J10)

- The scored questions never ask for a transfer, so the README used to say the draft tool "was never called". One
  separate run now asks the Q1 scenario and then for a draft (`config/eval.toml [draft]`, question text and trace path
  there). Recorded once with `python -m agent ask` against fresh seed databases: the answer passed the Q1 oracle with
  100 % provenance, 10 tool calls, 1 write call (`create_transfer_request`, 360 EA, status `draft`, released by nobody),
  USD 0.28.
- `eval/draft.py` is the one reader. It refuses the trace when the question differs from the config, when any write
  call goes to something other than the draft tool, or when a request is not in draft status. `eval/report.py`
  (results.md section and a README numbers line) and `scripts/build_viewer_data.py` (viewer section "One write: a
  draft, never a release", with the six endpoints that are not tools) both read it, so they cannot disagree.
- The evaluation totals are unchanged: the draft run is not one of the 40 scored runs and its cost is shown apart.
  "0 write calls" stays where it describes the scored runs and the ablation; the README table row, `docs/submission.md`,
  the deck label and the judge-day answer now say one recorded run makes one draft.
- The video v2 line "zero write calls" describes the 40 scored runs and stays as it is; the video is not rebuilt.
- Not a frozen-question change: `eval/questions.toml` stays at version 1; the draft question lives apart.
- Rollback: set `trace = ""` in `config/eval.toml [draft]` (the section disappears from results.md, the README and the
  viewer), run `python -m eval.report` and `python -m scripts.build_viewer_data`, or revert the commit.

## D30: A sourced reason the problem is real (JP2)

- README gets `## Why this problem is real` after the opening problem paragraphs and before "From the post to the
  build", with the text prepared in the pre-submission review (T2) word for word. It links the 2nd Brain Labs post and
  Siemens' *True Cost of Downtime 2024* PDF. Both links were fetched once on 3 Dec 2026: the post answered 200
  `text/html`, the PDF 200 `application/pdf`. The figure is the report's own sentence on page 3 ("An hour's downtime in
  a large Automotive plant now costs $2.3 million an hour"); it is a general downtime cost, and the section says the
  project claims no savings.
- `config/sources.toml` lists each outside source (id, author, title, URL, page, exact quote, when checked).
  `tests/test_sources.py` allows a number in that README section, or in a deck line that names a source, only when it
  appears in a listed source, requires every link in the section to be a listed source, and rejects savings claims in
  the README, deck and submission text. Sabotage cases (2.3 → 3.2, page 3 → 7, an unlisted link, a savings sentence)
  are part of the test. Adding a source means a new `[[source]]` entry, not a code change.
- Deck slide 2 gets one footer line: "Siemens, True Cost of Downtime 2024, p. 3: one hour of downtime at a large
  automotive plant costs USD 2.3 million". The deck's number sources now include `config/sources.toml`.
- While the deck was rebuilt, two images were cropped (image files only, no generator change): slide 4 shows turns 3–4
  of the Q1 trace with the cross-reference row open (`deck/img/q1-trace-crossref.png`, 650 × 630 from the old
  1200 × 1000 image, about 1.8 times larger on the slide), and slide 8 uses the phone screenshot cut just below the
  first button (`deck/img/phone-ms-top.png`) so the second button no longer shows half cut. Slide 5 stays: its two
  cards span the full width, so a crop would not enlarge them. The unused `deck/img/q1-trace.png` is removed.
- The Bahasa Melayu section gets the same fact in one sentence.
- Rollback: revert the commit and rebuild the deck with `python3 -P -E ~/hackathon/pakej dek ~/shortage-bridge`.

## D31: The deck is hosted on the viewer's domain (JP3)

- Decision: the pitch deck is served at `https://shortage-bridge.sasateguh.com/deck.pdf`, from the same nginx container
  as the viewer. `deploy/deploy.sh` exports `docs/deck.pdf` from `git archive HEAD` and `deploy/stage.py` copies it into
  the image (it refuses a file that does not start with `%PDF-`). nginx serves it as `application/pdf`, inline, with
  `Cache-Control: no-cache` so a rebuilt deck shows at once.
- Why: a GitHub blob link opens only once the repository is public and shows GitHub's PDF preview; the form's
  "PPT Link" needs a link that opens without signing in at any time.
- One URL everywhere: `config/viewer.toml links.deck` is the source; the submission kit, `docs/submission.md`, the
  first link under the README tagline and the video end card text (`video/filem.json`, used at the next video build)
  carry the same URL, and `tests/test_deploy.py` fails if any of them differ. The README documentation table still
  points at `docs/deck.pdf` in the repository and names the hosted copy.
- Rollback: `bash deploy/deploy.sh --undur`, then revert the commit (links go back to the GitHub blob).
- Found on the first deploy: `/deck.pdf` had been requested before it existed, and the 404 carried
  `Cache-Control: public, max-age=86400` (nginx `add_header ... always` applies to errors too), so Cloudflare kept
  serving the 404 after the file was live. Missing files in long-lived locations now go to `@missing`, a 404 with
  `Cache-Control: no-store`; `tests/test_deploy.py` guards it. The one cached 404 needs a single-URL purge through
  the host's purge tool.

## D32: The live-update scene shows the patch, the discover build and the new tool call (JP1)

- Before: the live-update scene played the terminal recording from step 3 (the control build without `--discover`),
  so the Synapse "Endpoints Not Found" box filled the screen while the voice said "One synapse build --discover", the
  patch was never shown, and step 6 (`plant B  get_item_quality_holds(code=KB-30588)`) was cut off before it appeared.
- Now: `video/panel.py` shows a voice scene as several real pictures in a row, set in `video/filem.json` "potong".
  The live-update line shows the committed patch (`patches/plant-b-quality-holds.patch`, the new route lit) for 2.9 s,
  then steps 4–5 of `docs/media/live.cast` with the lines the voice names lit in turn. The next line opens on step 6
  with the quality-hold call and the `PASS | correct True | provenance 100.0%` line lit, then the viewer's
  Before/After card. Every row is a line of the patch or the recording, wrapped at the terminal width; the answer
  JSON between the run summary and the PASS line is replaced by one grey row that says how many lines were skipped.
- Audio, captions (`video/demo.srt`), `video/skrip.json` and the voice timings are unchanged; only pictures moved.
  The control build without `--discover` stays in `demo/live_update.sh`, its log and the README.
- The panel label says what it is: "demo/live_update.sh, steps 4–6 (real terminal, pauses cut)". Rows appear on the
  voice's schedule, not the recorded one, which is what "pauses cut" means here.
- Rollback: drop "potong" from `video/filem.json`, give `rakaman.live` back its `babak`, `dari`, `hingga`, run
  `python3 video/susun.py`, `python3 video/rakam.py klip` and `pakej video bina|akhir`.

## D33: Proof under the tagline, repository metadata, rehearsal logs removed (JP4a)

- The README now carries one centred sentence under the tagline: 40 of 40 answers matched the SQL oracle, every number
  points to its tool call, and one `synapse build --discover` took plant B from 4 tools to 5. The figures are the
  "All" row and the "Live update" section of `eval/results.md`.
- GitHub About: the Website field is the viewer (`gilap meta --tulis`, from `hantar.json` demo) and the topic
  `synapse` is added (six topics). The repository stays private. The shorter About text with "40 of 40" was offered
  to `gilap meta`, which does not replace a description that is already set, so the current description stays.
- `runs/judge-day-20261202T002308Z.log` and `runs/live-update-20261202T002453Z.log` are removed: both carry the MCP
  client tracebacks fixed in the second rehearsal, and nothing else points to them. The clean second rehearsal log stays.
- The judge-day kit has a thirteenth answer: why the first build in the live update finds nothing (the control
  build without `--discover`). It describes what `demo/live_update.sh` and `scripts/check_update.py` already do.
- A dry run of the public door 20 hours before the close returns `buka`.
- Rollback: `git revert` this change; `gh api -X PATCH repos/aimanmalib/shortage-bridge -f homepage=` and drop the
  topic with one `gh api -X PUT …/topics`.

## D34: Continuous integration on GitHub Actions (JP7)

- `.github/workflows/ci.yml` runs on every push to `main` and every pull request: Python 3.12, the pinned
  `requirements.txt`, `python -m pytest tests -q`, then `bash demo/run.sh --replay` with an empty `ANTHROPIC_API_KEY`.
- Actions `checkout@v7` and `setup-python@v7` (Node 24; v4/v5 warned that Node 20 is deprecated). No secrets,
  `permissions: contents: read`, 15-minute timeout. The model is never called: unit tests use fake
  clients and the replay serves recorded tool calls to freshly seeded databases.
- Checked first in a `git archive` copy with a fresh virtual env and no key: 235 tests passed, replay
  "12/12 tool results identical · oracle PASS".
- The README badge was added only after the first run on `main` finished green.
- Rollback: delete the workflow and the badge line in the README.

## D35: Held-out questions (JP5)

- `eval/heldout.toml` (version 1) holds four questions written after the frozen set, the system prompt and the answer
  schema were frozen: H1 another work order whose correct answer is "no" (plant B can supply part of the shortage, not
  all), H2 another work order at another scenario time, H3 a 24-hour window, H4 a 48-hour window from the next morning.
- Recorded before the first run: written 2026-12-03T09:18:58Z, sha256 `f4596c3bc04dd52a319f9f3d144bcf325913f1de25e2af9750f9fbb158a93575`.
- The unchanged `eval/oracle.py` scores them: `eval/run_eval.py --questions FILE` loads another question file and scores
  each run with `Oracle.answer` on that file's question (identical to `expected()` for the frozen questions; tested).
- `config/system_prompt.md`, `agent/schema.py`, `eval/score.py` and `eval/questions.toml` are not touched for them.
  Their numbers are reported apart and never added to the 40 frozen runs; failures are reported with the reason from
  the trace.
- Result (`runs/heldout-20261203T092946Z/`, model `claude-opus-5-5`, N = 3 each): 12 of 12 passed, provenance 100 %,
  0 write calls, USD 2.17 of the 40 cap. `eval/report.py --heldout` writes the section in `eval/results.md` and one
  README bullet; the 40 frozen runs and their totals are unchanged. The viewer does not show this section.
- A first attempt (`runs/heldout-20261203T091938Z/`) was cut by the builder's 580 s shell timeout after 11 runs
  (all 11 passed), before `summary.json` was written. Its traces stay committed; the report reads only complete
  folders, so the full run above is the one reported.
- Rollback: delete the held-out section from `eval/results.md` and the README; the frozen numbers do not change.

## D36: Phone hero shows the replay on the first screen (JP9)

- At 600 px and below, `.hero-copy` becomes `display: contents` and the hero grid orders title, replay frame, lede,
  buttons. Desktop and tablet layouts are unchanged. CSS only: no new feature, no blur or backdrop-filter.
- Measured in WebKit by `scripts/viewer_shots.py`: the frame used to start at 665 px (iPhone 13 EN, screen 664 px),
  719 px (iPhone 13 BM) and 757 px (320 x 640), all below the first screen; now 287, 287 and 326 px. The script fails a
  phone view when the frame starts lower than `config/viewer.toml [shots] frame_top_max` (0.6) of the screen height.
- Trade-off: on phones the visual order (frame before the buttons) differs from the tab order (buttons, then the
  replay's Pause button). Kept, because the frame holds only that one control.
- Rollback: delete the 600 px block in `viewer/viewer.css` and redeploy.

## D37: No hosted Synapse variant (JP6 skipped)

- The hosted variant was optional and needed the owner's own Synapse console key in `.env` by Thu 3 Dec 21:00 MYT.
  At 21:02 MYT no `SYNAPSE_API_KEY` was set, so the variant is skipped. The builder does not create accounts.
- What stays: both MCP servers are generated with `synapse --local` and the bring-your-own Anthropic key
  (`docs/SYNAPSE-FIELD-NOTES.md`); the README, viewer and numbers do not mention a hosted variant.
- Rollback: none needed. Adding the variant later would be new scope, which the plan freezes on Fri 4 Dec 06:55 MYT.

## D38: AI statement reduced to the minimum true facts (JQ1)

The owner's rule of 3 Dec 2026 is that the AI statement states only true facts, kept to the minimum. The README section "Use of AI tools" and `AI_USAGE.md` now say which AI tools were used and where: Claude Code wrote the code, Synapse CLI used Claude to name and describe the generated tools, the agent calls Claude at run time, the video voice is the author's cloned voice, and the oracle has no model in it. The story of how the build was run is gone from both files; the video's closing card and `docs/submission.md` already said the same minimum and are not changed. The judge-day kit opens with the same facts, answers "Who wrote the code?" the same way, and adds "Whose idea was it?" for a judge who asks (14 questions now). `tests/test_honest_text.py` fails if the removed wording returns to the README, `AI_USAGE.md`, `docs/submission.md` or the deck text. Rollback: revert this commit.

## D39: deck names the scenario post and the held-out result (JQ2)

Slide 2 keeps the Siemens line and adds a second source line under it: Praveen Yalavarty, "The Part Was on a Shelf the Whole Time", 2nd Brain Labs blog, July 2026. The month comes from the post itself (`datePublished` 2026-07-28, fetched once on 3 Dec 2026), and `config/sources.toml` now records it as `published`, so the existing rule still holds: a number on that slide must appear in a listed source. Slide 6 adds one line above the source line: held-out questions written after the freeze, 12 of 12 passed (H1 to H4, 3 runs each), the same figures as the Held-out section of `eval/results.md`. Slide 8 is unchanged until the video link exists (JP4b). `tests/test_sources.py` checks that the deck names the post with its date; a wrong year turns it red.
- Rollback: revert this commit and run `pakej dek` again; the previous deck sha is in git history.

## D40: README shows the Synapse steps without a key (JQ3)

Judges without an Anthropic key could already replay the recorded run (`demo/run.sh --replay`), but could not see the Synapse part of the live update for themselves. The README now has a subsection "The Synapse steps without a key" at the end of "Live update": eight commands in a throwaway copy, auto mode without `--smart-names`, `--provider ollama` only to pass the CLI's provider check. Before the text went in, the eight lines were run once, verbatim, in a fresh clone of HEAD with `ANTHROPIC_API_KEY` and `SYNAPSE_API_KEY` unset, no Ollama installed, Synapse CLI 0.1.9 on Node 22. Measured: 8 endpoints and 4 tools before the patch, "Endpoints Not Found" without `--discover`, 9 endpoints and 5 tools with it, new tool `item_quality_holds`. The prepared numbers matched, so the text is used as written; the raw output is `runs/no-key-synapse-20261203T192928Z.log`. In a clone the committed `synapse_auto_server.py` already exists, so the new builds write `synapse_auto_server_2.py` and `_3.py` and the final `grep -c` prints one count per file (4, 5, 4); the repo's `systems/` and `patches/` were not touched. The judge-day FAQ "Can I try it without an API key?" points to the subsection.
- Rollback: revert this commit; the replay path is unchanged.

## D41: Q4 and the live update replay without a key (S1)

`demo/run.sh --replay` used to refuse Q4 with exit code 2: a question asked after the live update needs plant B's rebuilt server, and the rebuild needed Synapse. A judge without a key could replay Q1 to Q3 and had to take the update on trust.

- `runs/servers/plant-b-inventory-after-quality-holds.py` is the server `synapse build --discover` writes for the quality-holds update. Synapse CLI 0.1.9 generated it on 4 Dec 2026 in a temporary copy (patch applied, then `scripts/build_servers.sh plant_b_inventory --live-update --discover`); nobody wrote or edited it. Its SHA-256 starts `50cc2b75` and is the one in `runs/tools-B-after.json` and in the `tools_list` event of every recorded Q4 trace (28 traces, 30 Nov to 2 Dec), so it is the file those runs used. `tests/test_replay.py` checks the hash against every Q4 trace and checks that the file exposes exactly the configured endpoints.
- `config/endpoints.toml` names that file as the update's `recorded_server`. `eval/replay.py` replays an `after_update` trace in a temporary copy: `git apply` of the update's patch on plant B's app, the recorded server copied to the path the client always opens, fresh databases, both apps, every tool call compared byte for byte, the recorded answer scored by the oracle with holds visible. Synapse is not run. Held-out traces replay the same way (question files in `config/eval.toml [replay]`), and a question id in place of a trace picks that question's default run.
- `demo/live_update.sh --replay` runs Q1, the update and Q4 and prints what changed: plant B 4 to 5 tools, usable quantity 360 to 180 EA, the lot left out and why. `demo/judge_day.sh` without a key runs it in place of the Q1 replay alone. CI runs it on every push with an empty key.
- Measured on the build host on 4 Dec 2026 with no key set: all 40 runs of the final evaluation and all 12 held-out runs replayed with every tool result identical and an oracle PASS, 594 and 160 tool calls (`runs/replay-all-20261204T1100Z.log`).
- Why a kept file and not a rebuild inside the replay: a rebuild needs Node.js and Synapse, and `--smart-names` needs a key. Without smart names the new tool is called `item_quality_holds`, so the recorded calls to `get_item_quality_holds` would not match. The Synapse steps a judge can run without a key stay in the README (D40).
- Not changed: the oracle, the scorer, the questions, the system prompt, the answer schema, `systems/` (baseline hashes) and the committed servers.
- The demo scripts now pass an empty argument list in the form bash 3.2 accepts under `set -u` (the macOS default shell).
- Rollback: revert this commit; `--replay` then refuses Q4 as before.

## D42: Ask it live, a hosted page where a visitor asks the real agent (S2)

Until now a judge without a key could only watch recordings or replay them. `https://shortage-bridge.sasateguh.com/ask` lets them ask.

- Same agent, same oracle. The service (`deploy/ask/`) calls `agent.loop.run_question` with the frozen system prompt and answer schema, and scores prepared questions with `eval/oracle.py` and `eval/score.py`. None of those files changed. A visitor's own question is answered and its provenance checked, but nothing claims it is scored.
- Fresh state for every question: a temporary copy of `config/` and `systems/`, databases built from the seeds, both apps, both generated servers, deleted afterwards. The one write the agent can make, a draft transfer request, lands in that copy. Q4 uses the patch and the server Synapse wrote for the update (D41). One question runs at a time because the plant apps use the fixed ports of `config/ports.toml`; up to 3 wait.
- Limits are values in `config/ask.toml`, read by `deploy/ask/limits.py`: 5 questions an hour for one visitor, 60 a day for everyone, USD 15 of model spend in total, at most USD 1 for one run, and a run is stopped after 180 s. The service adds up the cost of a run's responses as they arrive and stops the run at the per-run cap; a run starts only while that much is unspent, so the total cannot be passed by more than one response. A run with no price is charged the cap. A refusal names its reason, and the page says it in plain words and links to the recorded runs. A `STOP` file in the state folder closes asking without a deploy.
- A visitor is a salted hash of their address (an IPv6 address counts by its /64, since one connection owns all of it). Behind the CDN the visitor's address is read from `CF-Connecting-IP` only when the reverse proxy saw a CDN address; a caller who reaches the origin directly cannot pick their own bucket.
- The page (`viewer/ask.html`, `ask.css`, `ask.js`) reuses the viewer's tokens and components. Its own part is the live run: plant A's calls in a left lane, plant B's in a right lane, the agent's turns between them, and an answer card whose fields are visible from the start as the form the agent has to fill in. Words are in `viewer/locales/ask.en.json` and `ask.ms.json`. It gets events by long polling rather than a stream: an empty request returns after 20 s, well under the CDN's 100 s limit, and nothing depends on a proxy passing a stream through unbuffered.
- The viewer gains one link, "Ask it live", first in the top bar, from `config/viewer.toml [links] ask`; an empty value hides it. The "Limits" line about needing your own key now mentions the hosted page.
- Deploy: `deploy/ask/deploy.sh` stages from `git archive HEAD`, builds with the house build script, tests the image with no network and no key (the service starts closed; `python -m deploy.ask --selftest` builds a run's copy with the update, starts both apps and calls one tool on each server), then starts the container with one CPU, 768 MB, a read-only root and the key from `.env` in its environment. A second traefik file routes only `/api/ask/`. `deploy/ask/check.sh` runs from cron every 15 minutes and speaks once when the state changes.
- Measured before the first deploy, on the build host, through the page in real browsers against the local service: Q1 from WebKit as iPhone 13 passed the oracle (11 tool calls, 37.3 s, USD 0.18); Q4 from Chromium at 1440 px passed (11 tool calls, 35.7 s, USD 0.21, plant B 5 tools with the new one marked). No console errors, no horizontal overflow, every touch target at least 44 px (`scripts/ask_shots.py`).
- Not done: no accounts, no stored history beyond 72 hours, no streaming of the model's text token by token.
- Rollback: `bash deploy/ask/deploy.sh --buang` removes the route and the container, and `ask = ""` in `config/viewer.toml` hides the link; the viewer and the recorded runs are untouched. Or revert this commit and redeploy the viewer.
- Deck, same day: slide 7 no longer says that asking needs your own key without mentioning the hosted page, and slide 8 "Try it" opens with the Ask it live link and names the no-key replay; its phone picture is the current viewer with the new top-bar link. Regenerated with the house deck tool; no number changed.

## D43: Fixes after an independent review of Ask it live (S2)

A second reviewer read the service and the page with fresh eyes on the evening of 4 Dec 2026, a few hours after the first deploy. One finding was high, six medium, the rest small. All were fixed the same night.

- Path arguments. Measured with the real generated servers and no model: `get_part_with_stock(part_no="../admin/audit-log")` returned plant A's audit log, and `get_item_stock(code="../admin/stats?x=")` returned plant B's admin counts. The servers write a path argument into the URL unencoded and the HTTP library resolves `..`. The sentence "admin endpoints are not tools" was true and still did not mean they could not be reached. `agent/mcp_client.py` now reads which arguments each generated tool puts into its URL and refuses a value there that is not a plain identifier; the server is not called. This changes the agent after the evaluation was recorded, so it was checked against the record: none of the 2670 tool calls in the committed traces is refused, and the replay of recorded runs still matches byte for byte. The generated files, the prompt, the schema, the oracle and the scorer are unchanged. The client-configuration hash changes, because that file is part of it; the recorded traces keep the hash they were made with.
- Spending. A run's cost used to reach the counter only when the run ended, so a container that died in the middle lost it; and a large request body was read whole before it was refused, which is one way to kill a 768 MB container. Now each priced response is added as it is read, the body size is refused from its header and reading stops at 4 KB, and the route refuses anything over 16 KB before it reaches the container. The budget check also leaves room for every question already accepted: with one run going and three waiting, the old check let the total pass by up to four runs.
- A run that fails before any model response costs nothing (it was charged USD 1). A stopped run whose responses had no price is charged the cap.
- The single worker survives a failure inside a run, including a counter file that cannot be written, and marks the run done either way. `/api/ask/health` reports whether the worker is alive, whether budget and today's limit allow another question, the share of the budget spent, and whether the last two runs ended on an error. `deploy/ask/check.sh` reads those and says what to change; it also warns at 70 % of the budget.
- Events are written to the run's folder as well as kept in memory, so a finished run is readable after a restart, and pruning runs every ten minutes instead of only when somebody asks. "Kept for 72 hours, then deleted" is now what happens.
- A question is accepted only as `application/json` with a same-site `Origin` when the browser sends one. A page on another site can no longer spend a visitor's allowance.
- Page: the run's id is kept for the tab, so a reload shows the run again; a run that ended on an error is shown as failed instead of "done"; the page gives up with a plain message when nothing arrives for longer than the runs ahead could take; question buttons are disabled during a run and keep keyboard focus; a closed Ask button looks closed; match marks carry their meaning as text. Malay wording was corrected in six places.
- Smaller: the plant apps no longer inherit credential variables; a run never stops plant apps it did not start; an error reaches the page as its kind only; `/ask/` redirects to `/ask`.
- Left as it is: a visitor with both IPv4 and IPv6 can be counted in two buckets, since the daily and total limits still hold; the model's intermediate reasons for rejecting an answer are shown in English on the Malay page.
- Rollback: revert this commit and redeploy both containers; or `bash deploy/ask/deploy.sh --undur` for the service alone.

## D44: The demo video link goes everywhere at once (JP4b)
The author uploaded the demo video to YouTube (Unlisted) and the link is recorded in the entry's submission record. On 4 Dec 2026
the link was placed in every public surface from one value, `config/viewer.toml [links] video` with `video_seconds = 112` (the file
is 112.4 s, measured with ffprobe):

- README: the first link under the tagline is "▶ demo video, 1 min 52 s"; the viewer paragraph no longer says the link is coming.
- Viewer: the top bar shows the video link with its length (data rebuilt; the page code already read these two keys).
- Deck: slide 8's first bullet is "Demo video, 1 min 52 s: <link>", regenerated with the house deck tool; checks pass, the
  slide was looked at as an image, nothing overlaps. No number changed.
- Submission text and kit: the `<<youtube>>` slot is replaced by the link.
- Tests: `test_every_public_video_link_is_the_configured_video` (README first link, submission text and deck bullet equal the
  config value and its length) and the kit test now checks that form and viewer carry the same video link; the kit's "open
  field" count follows the remaining slots instead of a fixed 1. Both were seen red with a wrong value.
- The phone picture on slide 8 predates the video link in the viewer's top bar; it still shows the real viewer and was left.
- Rollback: set `video = ""` and `video_seconds = 0`, remove the README link and the slide bullet, regenerate the deck, deploy.

## D45: Freeze at tag v1.0.0 (JP8)

Every planned row before the freeze is done or skipped, CI is green on the last commit, and the video link is in place, so
the freeze is made now rather than at the latest allowed time (Saturday 5 December, 09:00 MYT).

- `CHANGELOG.md`: the `[Unreleased]` section becomes `[v1.0.0] - 2026-12-04` with one line saying it is the version entered
  in the Vibe-a-thon with 2nd Brain Labs, Track 3. Nothing else changes.
- `git tag -a v1.0.0 -m "Vibe-a-thon submission"` on this commit, pushed to GitHub and the local mirror.
- After the tag the repository is frozen until results are announced: no commits, no pushes, no Dependabot merges. The
  runner gate refuses any commit that descends from the tag or is dated after the freeze time.
- Rollback: none planned. A blocking fault found after the tag is reported to the owner instead of fixed in the repository.

## D46: Fixes after the freeze for judges (v1.0.1) (JR3, JR5)

A review of the judge's path after the v1.0.0 freeze found faults a judge would meet on their own machine and in the
hosted page. They are fixed in a narrow window (commits naming a JR row, before Saturday 5 December 08:30 MYT) and the
window closes with tag v1.0.1. No feature, plant source, generated server, prompt, schema, question, oracle or score changes.

- JR3: `demo/reset.sh` checked the plant sources with `sha256sum`, which macOS does not have. `demo/common.sh` now has
  `check_sha256`, which reads the same `tests/baseline_sha256.txt` with the venv Python and `hashlib`, so one code path
  runs on Linux, macOS and WSL. `ensure_venv` refuses a Python older than 3.12 (macOS ships 3.9) with one sentence and
  exit 2, before any `.venv` exists. `tests/test_demo_portable.py` covers both; putting `sha256sum` back turns it red.
- JR5a: the hosted page uses a server-side fallback model, `claude-opus-4-8`, which had no price in `config/agent.toml`, so
  a run it answered was counted at the per-run cap instead of its cost. Its price from the official pricing page is added
  (input 5.00, output 25.00, cache write 6.25, cache read 0.50 USD per million tokens). `[limits]` in `config/ask.toml` is
  unchanged.
- JR5b: `.github/dependabot.yml` sets `open-pull-requests-limit: 0`, so no update pull request appears while the entry is
  judged.
- JR5c: the About section of `docs/submission.md` is replaced by the shorter first-person text prepared for the form.
- JR3 (later): `opentelemetry-api` is pinned at 1.45.2. Release 1.46.0 (a transitive dependency of `anthropic`) changed
  `get_logger`, and FastAPI 0.165's request telemetry then raises TypeError, so a fresh `pip install` failed 12 tests on CI.
- JR2: the viewer's first hero button is "Ask it live" (primary, to `config/viewer.toml links.ask`, Malay = the top bar's
  words), "Open a recorded run" is the outlined second button and "Read the code" a text link; on phones the two buttons
  stack at full width. An empty `links.ask` hides the first button and the recorded run becomes primary again, so there
  is never a dead link. The README and viewer screenshots are retaken.
- JR6: the live update a judge can run on the hosted page is recorded separately as D47.
- Close: the window ends with tag `v1.0.1` and a `[v1.0.1]` section in `CHANGELOG.md`; no commit follows the tag until the
  results are out.
- Rollback: `git revert` of the JR commits and `bash deploy/ask/deploy.sh --undur` for the hosted page, `bash deploy/deploy.sh --undur` for the viewer.

## D47: Judges can run the live update on the hosted page (JR6)

- Context: the live update (Synapse rebuilds plant B's MCP server after a code change, and the agent answers Q4 with the new
  tool) could only be replayed from a recording or run locally with Node. Judges asked to trigger it themselves.
- Decision: with Q4 picked, the Ask it live page offers "Run the live update here". The `ask` image carries Node 22 and
  Synapse CLI 0.1.9 (the version the repository's servers were built with). In the run's temporary copy the service builds
  plant B's server before and after `patches/plant-b-quality-holds.patch` (`synapse -y build --local --auto --discover
  --provider ollama`, no key in that process, no `--smart-names`), streams each line Synapse prints to plant B's lane, then
  asks Q4 with the server it just built and the oracle checks the answer (`deploy/ask/live_build.py`).
- Bounds: switch `config/ask.toml [live_update] enabled` (false = the page and API as in v1.0.0); `[limits]` unchanged, and
  the build counts inside the same run time limit. `systems/`, `patches/`, the generated servers in the repository, the
  prompt, the schema and the oracle are not touched.
- Checked before merging: a separate candidate container ran it 3 times, plant B went 4 -> 5 tools each time and Q4 passed
  the oracle 3/3 (`runs/jr6-live-update-check-20261204T180324Z.log`). Tests use a fake `synapse` (no network).
- Build: the image is built on the remote builder (`BINA_IMEJ_LOKAL=0`), because the Synapse stage compiles tree-sitter with
  g++ and a local build would leave that cache on the shared disk.
- Rollback: `bash deploy/ask/deploy.sh --undur`, or set `enabled = false` and redeploy; `git revert -m 1` of the merge.

## D48: Container health checks follow the house policy

- Context: both containers were checked every 30 s, and each check of `ask` loaded the whole app (FastAPI, the agent, the
  run manager) only to ask the local service whether it was up. The entry's results are out, so commits after tag
  `v1.0.1` are allowed again (D46).
- Decision: both `HEALTHCHECK` lines use an interval of 120 s, 3 retries, a 30 s start period and a 2 s start interval.
  The `ask` check runs `python -m deploy.ask.health`: standard library only, port from `config/ask.toml`, exit 0 only when
  `/api/ask/health` answers 200 with `"ok": true`. `python -m deploy.ask --health` calls the same function. The web check
  keeps its command.
- Measured (the `ask` image, one CPU, no network, median of 7 checks): 1.56 s of CPU per check before, 0.12 s after. At one
  check per interval that is about 0.052 of a core before and about 0.001 after (calculated).
- Live, web (24 Dec 2026, image `e341574-202612240709`): healthy 3.8 s after the container started (first check passed), and
  the public `/healthz` answered 200 on the first try. The rollback image is `d6fe4da-202612041946`.
- Live, ask (24 Dec 2026, image `41fbebe-202612240747`, built on the remote builder as in D47): healthy 2.8 s after the
  container started (first check passed). The public `/api/ask/health` answered 404 on the first try, while the route was
  picking up the new container, and `"ok": true` on the second, 10 s later. Both live containers now meet the policy
  (2 of 2). The rollback image is `d6fe4da-202612041944`.
- Trade-off: a service that stops answering is marked unhealthy after about 6 minutes instead of about 90 seconds.
- Not done: `compileall`. The image's standard library already ships its `.pyc` files, and compiling `/app` would put
  `__pycache__` folders inside `systems/`, which every run copies and whose sources `demo/reset.sh` checks by hash.
- Tests: `tests/test_health_probe.py` (policy values of both Dockerfiles, no app import, port from config, answers).
- Rollback: `bash deploy/deploy.sh --undur` and `bash deploy/ask/deploy.sh --undur`, or `git revert` of the commit and a
  deploy of both.
