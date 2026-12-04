# Submission text: Shortage Bridge

A description of the project for any page that asks for one. The official Vibe-a-thon form is a Google Form that takes
links only (repository, deck, video); its fields are listed in `config/submission_kit.toml`. Numbers come from
[`eval/results.md`](../eval/results.md); `tests/test_submission.py` checks them. A slot written as `<<…>>` is not known
yet: `<<youtube>>` is the video link after upload, `<<borang>>` is any field a form asks for that this file does not cover.

## Project name
Shortage Bridge

## Tagline
Find the part that is already on another plant's shelf, by asking two systems that never talked.

## Track / category
Track 3: A copilot that works across two systems

## Try it
- Ask it live (the agent answers your question, no key needed): https://shortage-bridge.sasateguh.com/ask
- Recorded-run viewer: https://shortage-bridge.sasateguh.com/
- Video: https://youtu.be/PspFsmzYKjI
- Repository: https://github.com/aimanmalib/shortage-bridge
- Pitch deck: https://shortage-bridge.sasateguh.com/deck.pdf

## About the project
<!-- huraian mula -->
### Inspiration
A production line stops because one brake part has run out, while the same part, at a compatible revision, sits on a
rack at a sister plant. Nobody at the first plant can see it. The two plants run different software, use different item
codes, count in different units and spell revisions differently. The only table that links their part numbers lives
inside one of the two systems. 2nd Brain Labs' post "The Part Was on a Shelf the Whole Time" describes this problem;
Shortage Bridge is our attempt to answer it with Synapse.

### What it does
A planner at plant A asks a plain question: can plant B cover this shortage, how many units can we actually use, from
which lots and bins, and when will they arrive? The agent answers by calling plant A's ERP and plant B's inventory
system, each through its own MCP server that Synapse CLI generated from the unchanged application code.

To get the answer right it has to find the item link in plant A's cross-reference table, convert plant B's boxes into
single units, accept a newer revision but never an older one, leave out boxes that plant B has already promised to its
own orders, and work out the arrival time from plant B's dock cutoffs and the lane between the plants. The answer comes
back in a strict schema, and every number in it points to the tool call that produced it.

During the demo, plant B's team adds an endpoint that lists quality holds. `synapse build --discover` updates the same
server, plant B goes from 4 tools to 5, and the next question uses the new tool with no change to the agent. The answer
changes for a real reason: one lot that counted before is now on hold.

### How we built it
Plant A is a FastAPI app and plant B is a separate FastAPI app with its own conventions, both on SQLite with fictional
data. Synapse CLI turned each one into an MCP server. Plant A exposes 7 tools and plant B 4; endpoints that release
transfers, delete orders, adjust stock or administer the system are never given to Synapse, so they do not exist as
tools. The agent is Python using the official MCP and Anthropic SDKs with `claude-opus-5-5`; it lists the tools again
for every question, which is why a new endpoint is picked up without a restart.

Correctness is measured, not claimed. An independent oracle written in plain SQL reads both databases and computes the
right answer for each of four frozen questions. A run passes only if every structured field equals the oracle's and every
cited number appears in the output of the call it cites.

### Challenges we ran into
Plant B was first written in Flask. Synapse found its routes, but the generated tools kept Flask's path placeholders as
literal text, so the agent could not pass an item code. Plant B moved to FastAPI with deliberately different naming
instead. The first live answer also had the right numbers and no evidence, because the model could not see the tool call
ids; each tool result now starts with its call id.

### Accomplishments that we're proud of
Over the full evaluation, 40 of 40 runs passed the oracle (100 %) with 100.0 % provenance, and the agent made 0 calls to
an endpoint that writes. One separate recorded run asks for a draft transfer request: it passed the Q1 oracle,
made 1 write call and the request came back in draft status for a planner to release. Q1 to Q3 need both plants; Q4 comes after the live update. The first system prompt passed 38 of
40, with two Q4 misses; the evaluation that found them also showed what to fix. Giving the agent every endpoint instead
of the selected ones still passed, 30 of 30, but cost 53191 input tokens per run against 34326.

### What we learned
Fewer, well-chosen tools matter more for cost than for accuracy here, and the safety line is easiest to hold when the
dangerous endpoints never become tools at all. Measuring against an oracle changed how we built the agent: every
failure pointed to a specific missing step.

### What's next
Pass query parameters through as tool arguments once the generator supports them, add authentication to the sample apps,
and try the same pattern with a third system.
<!-- huraian akhir -->

## Limitations
- Both plants are small sample apps with fictional data. The point is the shape of the problem, not the scale.
- Ten runs per question is a small sample. With the first system prompt, Q4 passed 8 of 10: in both misses every number, lot, bin and time matched the oracle, and the agent added a "left out" entry for the 3 reserved boxes of a lot it was already using. System prompt v2 says a lot in use is never left out, and Q4 then passed 10 of 10. The earlier runs stay in eval/results.md.
- The generator does not turn query parameters into tool arguments, so list tools return everything and the agent filters.
- The hosted Ask it live page answers a few questions per visitor on the author's key; anything beyond that needs your own Anthropic API key. The recorded-run viewer calls no model.
- The sample apps have no authentication and listen on `127.0.0.1` only.

## AI disclosure
Built with Claude Code using Anthropic's Claude models. Synapse CLI used Claude to name and describe the generated tools,
and the agent calls Claude at run time. The oracle that judges the answers is plain SQL with no model in it. The video
narration is the author's cloned voice. Full statement: `AI_USAGE.md` in the repository.
