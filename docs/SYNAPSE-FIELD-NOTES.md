# Synapse CLI field notes

What we measured while building Shortage Bridge with Synapse CLI **0.1.9** (`@2ndbrainlabs-ai/synapse-cli` from npm,
Node 22, local mode with an Anthropic key, telemetry off). Each note gives the command that shows it and what came back.
The decision behind each one is in [`02-DECISIONS.md`](02-DECISIONS.md). These are notes from one project on two small
apps, not a review of Synapse.

## 1. Flask `<name>` path segments stay in the URL as text

Plant B was first written in Flask (commit `10072ba`). Synapse detected it as `python / flask` and found every route, but
the generated tools kept Flask's `<code>` and `<id>` segments as literal text and took no argument for them.

Reproduce (re-run on 1 Dec 2026 with the same result as on 30 Nov):

```bash
T=$(mktemp -d)
git archive 10072ba systems/plant-b-inventory | tar -x -C "$T"
cd "$T/systems/plant-b-inventory"
SYNAPSE_TELEMETRY=0 synapse -y build --local --auto --all-endpoints
grep -n '<code>\|<id>' synapse_auto_server.py
```

Result:

```text
32:    url = f"{os.environ["ENDPOINT_BASE_URL"]}/api/items/<code>/stock"
44:    url = f"{os.environ["ENDPOINT_BASE_URL"]}/api/items/<code>/reservations"
80:    url = f"{os.environ["ENDPOINT_BASE_URL"]}/api/lots/<id>"
```

The functions are `def item_stock() -> dict:` with no parameters, so the agent cannot name the item. Giving the endpoint
as `/api/items/{code}/stock` in `--endpoints` was rejected as not found. With FastAPI's `{code}` syntax the same route
becomes `def get_item_stock(code: Any = None)` and the URL is filled in
(`systems/plant-b-inventory/synapse_auto_server.py` line 32). We moved plant B to FastAPI rather than edit the
generated file ([D8](02-DECISIONS.md)).

## 2. Query parameters do not become tool arguments

Plant A's `GET /api/work-orders` accepts `line`, `status`, `due_from` and `due_to`; plant B's `GET /api/items` accepts
`family`, `q` and `includeInactive`. The generated tools take none of them.

Reproduce: `grep -n '^def list_' systems/*/synapse_auto_server.py`

Result: `def list_work_orders() -> dict:` and `def list_items() -> dict:`. The list tools return everything and the agent
filters ([D8](02-DECISIONS.md)).

## 3. A POST body becomes arguments only when its model sits next to the route

When the transfer-request body model lived in plant A's `models.py`, `create_transfer_request` was generated with no
arguments. After the model moved into `app.py`, the same build produced
`create_transfer_request(part_no, rev, qty_ea, from_plant, to_plant, source_ref, wo_id, needed_by, note)`.

Reproduce: `grep -n '^def create_transfer_request' systems/plant-a-erp/synapse_auto_server.py` (commit `43c6abb` made the
move).

## 4. A local rebuild writes `synapse_auto_server_2.py` next to the old server

Rebuilding in a folder that already has `synapse_auto_server.py` does not overwrite it. Synapse writes
`synapse_auto_server_2.py`, so an MCP client pointed at the first file keeps the old tools.

Reproduce: `demo/live_update.sh`, then read the log it writes in `runs/`.

Result (`runs/live-update-20261130T123106Z.log`, lines 16 and 18):

```text
  Output      synapse_auto_server_2.py
[plant_b_inventory] synapse_auto_server_2.py -> synapse_auto_server.py (same path for the client)
```

`scripts/build_servers.py` moves the new file over the old path without changing its contents ([D11](02-DECISIONS.md)).

## 5. `--discover` adds a new endpoint in local mode

After the quality-holds patch adds `GET /api/items/{code}/quality-holds` to plant B, a rebuild with `--discover` adds the
tool: plant B goes from 4 to 5 tools, plant A stays at 7, and the server path and client config hash do not change.

Reproduce: `demo/live_update.sh`, then `demo/reset.sh` to undo it.

Result: `runs/tools-B.json` (4 tools) and `runs/tools-B-after.json` (5 tools, `get_item_quality_holds` added). Two
cycles in a row both exited 0 ([D11](02-DECISIONS.md)).

## 6. Generated servers need `mcp` 1.x

The servers start with `from mcp.server.fastmcp import FastMCP`, which `mcp` 2.x removed, and they import `requests`.

Reproduce: `grep -n '^from\|^import' systems/*/synapse_auto_server.py`

We pin `mcp==1.30.0` and `requests` in `requirements.txt` ([D8](02-DECISIONS.md)).

## 7. Telemetry and keys

Every script that calls `synapse` sets `SYNAPSE_TELEMETRY=0` (`scripts/build_servers.sh`, `scripts/build_servers.py`).
In local mode with `--smart-names`, tool names and descriptions are written by the Anthropic model on the key in your own
`.env`; nothing goes to a hosted Synapse account.

## 8. Without `--discover` a build reuses the scan made in the same folder

Synapse keeps its scan in `.synapse/surface_cache.json`. The field `repo_hash` is the SHA-256 of the system folder's
absolute path. A build without `--discover` reuses that scan when it runs in the same folder, even after the code
changed. When the folder is different (a fresh clone, a copy), the hash does not match and Synapse scans again.

Reproduce: `demo/live_update.sh`. Step 3 rebuilds plant B without `--discover` after the patch, step 4 with it.

Result (`runs/live-update-20261201T200114Z.log`):

```text
  i    Discover  Using the endpoints discovered on Nov 30, 2026, 11:37 AM (8 endpoint(s)). Run synapse build --discover to rescan.
  │  No detected endpoint matches: GET /api/items/{code}/quality-holds  │
plant B: 4 -> 4 tools
...
plant B: 4 -> 5 tools (new: get_item_quality_holds)
```

The same in a copy of plant B in another folder found all 9 routes without `--discover` and built 5 tools, because the
committed scan was made in this checkout's folder. Check the hash with:

```bash
cd systems/plant-b-inventory
python3 -c 'import hashlib, json, os; print(json.load(open(".synapse/surface_cache.json"))["repo_hash"] == hashlib.sha256(os.getcwd().encode()).hexdigest())'
```

`demo/live_update.sh` runs this check (`scripts/live_updates.py cache-here`) and builds once before the patch when it
fails, so step 3 always starts from a scan of the folder it runs in ([D23](02-DECISIONS.md)).

## 9. A path argument is written into the URL as it is

A generated tool builds its URL with an f-string, for example `/parts/{part_no}`, and does not encode the argument. The
HTTP library then resolves `..`, so a value such as `../admin/audit-log` asks for `/admin/audit-log`: a route that was
never passed to `--endpoints` and is not a tool. Only the HTTP method of the tool is available this way, so through
these servers that means other GET routes. Found on 4 Dec 2026 while reviewing the hosted Ask it live page.

Reproduce (no key; the first line needs no app at all):

```bash
.venv/bin/python -c 'import requests; print(requests.Request("GET", "http://127.0.0.1:8710/parts/../admin/audit-log").prepare().url)'
bash scripts/seed.sh && .venv/bin/python scripts/apps.py start plant_a_erp
ENDPOINT_BASE_URL=http://127.0.0.1:8710 .venv/bin/python -c 'import sys; sys.path.insert(0, "systems/plant-a-erp"); import synapse_auto_server as s; print(s.get_part_with_stock("../admin/audit-log"))'
.venv/bin/python scripts/apps.py stop
```

Result: the first line prints `http://127.0.0.1:8710/admin/audit-log`, and the tool function returns plant A's audit
log instead of a part.

What this project does: the generated files are not edited. The agent's MCP client reads which arguments each tool
puts into its URL and refuses a value there that is not a plain identifier, before the server is called
(`agent/mcp_client.py`, `tests/test_path_arguments.py`, [D43](02-DECISIONS.md)). None of the 2670 tool calls in the
recorded runs is affected. A generator that percent-encoded path arguments would make the check unnecessary. Not filed.

## Draft report for note 1 (not filed)

This is a draft. Nobody has posted it to the Synapse repository; the author decides whether to file it.

> **Local auto mode leaves Flask `<name>` path segments as literal text**
>
> Synapse CLI 0.1.9, `synapse -y build --local --auto --all-endpoints` on a Flask app with
> `@app.route("/api/items/<code>/stock", methods=["GET"])`. The route is detected, but the generated tool is `def item_stock() -> dict`
> and its URL is `/api/items/<code>/stock`, so the request goes out with the text `<code>` in it. The same route in
> FastAPI (`/api/items/{code}/stock`) generates a `code` argument. Expected: Flask `<name>` and `<type:name>` segments
> become arguments the same way. Steps and output: note 1 above.
