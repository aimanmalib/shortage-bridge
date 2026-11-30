# Architecture

Two systems that were built apart, two MCP servers that Synapse generates from their code, and one agent that asks both.
The agent keeps no database, cache or copy of plant data: every answer is computed from tool calls made for that question.

```mermaid
flowchart LR
  subgraph A["Plant A: regional ERP (FastAPI + SQLite)"]
    A_app["systems/plant-a-erp/app.py<br/>part numbers, EA, revision 'C'"]
  end
  subgraph B["Plant B: inventory app (FastAPI + SQLite, other conventions)"]
    B_app["systems/plant-b-inventory/app.py<br/>item codes, boxes of 12, 'REV-C', rack-bin"]
  end
  A_app -- "synapse build --local --auto --smart-names --endpoints" --> A_srv["MCP server A<br/>7 tools"]
  B_app -- "synapse build ... (--discover for the live update)" --> B_srv["MCP server B<br/>4 tools, 5 after the update"]
  A_srv <-- "stdio, tools listed again every question" --> Agent["agent/ (Claude Messages API)<br/>final_answer: strict schema + evidence"]
  B_srv <-- "stdio" --> Agent
  Agent --> Trace["runs/*.jsonl<br/>every call and result"]
  Trace --> Score["eval/score.py"]
  Oracle["eval/oracle.py<br/>SQL on both databases, no API, no agent"] --> Score
```

## Pieces

| Folder | What it is |
|---|---|
| `systems/plant-a-erp/` | The ERP of plant A. Source frozen after gate G0: `tests/baseline_sha256.txt` holds the hashes of `app.py`, `models.py` and `seed.sql`. |
| `systems/plant-b-inventory/` | Plant B's own inventory app, written in a different style. Same freeze rule. |
| `systems/*/synapse_auto_server.py`, `.synapse/` | The servers as Synapse wrote them. They are regenerated, never edited by hand. |
| `patches/plant-b-quality-holds.patch` | The "plant B team ships a new endpoint" change used by the live update. |
| `config/` | Ports, exposed endpoints, model and effort, evaluation size and spending cap, system prompt. Code reads these files. |
| `agent/` | MCP client (official `mcp` SDK, stdio), the tool loop and the strict `final_answer` schema. |
| `eval/` | Frozen questions, the independent oracle, scoring with machine-checked provenance, and the N-run harness. |
| `demo/` | `run.sh` for judges, `live_update.sh` and `reset.sh` for the live update. |
| `runs/` | Traces and logs from real runs: every tool call, result, model and token count. |

## One question, step by step

1. The agent starts both generated servers over stdio and lists their tools. It does this for every question, so a tool
   added by `synapse build --discover` is used on the next question without a restart or a config change.
2. Each tool is labelled with its plant (`A__…`, `B__…`) and sent to Claude with the question and the system prompt
   (`config/system_prompt.md`).
3. Claude calls tools. Each result goes back with its call id, so the model can cite the call that produced a number.
4. The answer must come through the `final_answer` tool: plant B code, usable quantity in EA, lots, bins, arrival time,
   excluded lots with reasons, covered work orders, an `evidence` list (field → call id) and a short narrative. The loop
   rejects an answer that cites a call that never happened or leaves a value without evidence, and sends the reason back.
5. The whole exchange is written to `runs/ask-<question>-<time>.jsonl`.

## Scoring

`eval/oracle.py` computes the expected answer from the two SQLite databases with plain SQL. It never calls the apps, the
servers or a model. `eval/score.py` passes an answer only when every structured field equals the oracle's (lists compared
as sets) and every cited number appears in the output of the call it cites, or follows from it by the documented box
conversion (boxes × box quantity = EA).

## Live update

`demo/live_update.sh` applies the patch, restarts plant B, runs `synapse build --discover` for plant B only, checks that
plant B gained exactly one tool while the server path and the client configuration hash stayed the same, and asks Q4.
`demo/reset.sh` undoes it and checks the plant sources against the baseline hashes.
