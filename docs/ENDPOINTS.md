# Endpoints: what each MCP server exposes, and why

Synapse CLI builds each server only from the endpoints listed in [`config/endpoints.toml`](../config/endpoints.toml).
`scripts/build_servers.sh` reads that file and passes the `exposed` list to `synapse build --endpoints`, so this page and
the generated tools can be checked against one source. Tool names come from Synapse's `--smart-names`; the recorded
`tools/list` output is in [`runs/tools-A.json`](../runs/tools-A.json), [`runs/tools-B.json`](../runs/tools-B.json) and,
after the live update, [`runs/tools-B-after.json`](../runs/tools-B-after.json).

The rule: expose what a planner needs to answer "can the other plant cover this shortage?", and nothing that changes
stock or releases goods. Anything that releases, deletes, adjusts or administers sits only under `not_exposed`. It never
becomes a tool, so the agent cannot call it, whatever the prompt says. `tests/test_config.py` and `tests/test_servers.py`
fail if one of those endpoints appears in the exposed list or in a generated server.

## Plant A: regional ERP (7 tools)

| Endpoint | Tool | Why the agent needs it |
|---|---|---|
| `GET /work-orders` | `list_work_orders` | Find the open work orders, their line, priority and due time. |
| `GET /work-orders/{wo_id}/shortages` | `get_work_order_shortages` | What is missing, in EA, and at which revision. |
| `GET /parts/{part_no}` | `get_part_with_stock` | Part description, unit of measure and plant A's own stock. |
| `GET /xref/{part_no}` | `get_cross_references` | The only place that maps a plant A part number to plant B's item code, box size and revision spelling. |
| `GET /supersession/{part_no}` | `get_revision_supersession_rules` | Which revisions may replace which. The rule is one way: a newer revision can replace an older one, not the reverse. |
| `GET /lanes` | `list_transport_lanes` | Transit time between the plants, for the arrival time. |
| `POST /transfer-requests` | `create_transfer_request` | Creates a **draft** transfer request. Status is always `draft`; a person releases it outside the agent. |

Not exposed: `POST /transfer-requests/{id}/release` (moves goods), `DELETE /work-orders/{wo_id}`, `GET /admin/*`.

## Plant B: in-house inventory app (4 tools, 5 after the live update)

| Endpoint | Tool | Why the agent needs it |
|---|---|---|
| `GET /api/items` | `list_items` | Plant B's item list, with its own codes and box quantities. |
| `GET /api/items/{code}/stock` | `get_item_stock` | Lots, revisions (`REV-B` style), boxes, rack-bin and dock for one item. |
| `GET /api/items/{code}/reservations` | `get_item_reservations` | Boxes already promised to plant B's own orders, which are not free to send. |
| `GET /api/shipping/cutoffs` | `get_shipping_cutoffs` | When each dock's last truck leaves today. A lot at a dock whose cutoff has passed leaves tomorrow. |
| `GET /api/items/{code}/quality-holds` | `get_item_quality_holds` | Added by the live update ([`patches/plant-b-quality-holds.patch`](../patches/plant-b-quality-holds.patch)). A lot on an active QA hold is on the shelf but not usable. |

Not exposed: `POST /api/adjustments` (changes stock counts), `DELETE /api/lots/{id}`, `GET /api/admin/*`.

## What "fewer tools" costs and buys

Synapse can also build a server from every route it finds (`--all-endpoints`). `eval/run_eval.py --ablation` does that in
a temporary copy of both systems and databases, asks Q1 to Q3 again, and counts tools, input tokens, pass rate and any
call to an endpoint that is not a GET. Those numbers are reported in `eval/results.md` once the full
evaluation has run; this page states only the design.

## Known generator limits that shaped the list

Measured with Synapse CLI 0.1.9 (details in [`02-DECISIONS.md`](02-DECISIONS.md), D8):

- Query parameters do not become tool arguments, so `list_work_orders` and `list_items` return everything and the agent
  filters. The lists are small by design.
- A POST tool gets body arguments only when the body model is declared in the same file as the route, which is why plant
  A's transfer-request models live in `app.py`.
- Path segments must use `{name}`. Flask's `<name>` stayed in the URL as text, so plant B runs on FastAPI with its own
  conventions (camelCase JSON, `{"error": ...}` bodies, box units) instead of Flask.

## Path arguments

An exposed tool such as `GET /parts/{part_no}` takes its argument as part of the URL path, and the generated server
writes the value in as it is. The agent's MCP client therefore accepts only a plain identifier there (letters, digits,
`.`, `_`, `~`, `-`). A value such as `../admin/audit-log` is refused before the server is called, so the routes under
"Not exposed" cannot be reached through an exposed tool either. See
[field note 9](SYNAPSE-FIELD-NOTES.md#9-a-path-argument-is-written-into-the-url-as-it-is).
