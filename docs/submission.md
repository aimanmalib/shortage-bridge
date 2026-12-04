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
I'm Aiman, a solo founder in Malaysia. Shortage Bridge is my Track 3 entry.

A line at plant A is 360 units short of a brake piston. Plant B has the same part on a rack, under another item code, counted in boxes of 12. Some boxes are an older revision and some are already reserved. The two plants run different software, and the only table that links their part numbers sits inside plant A's ERP.

I left both apps as they were. Synapse CLI 0.1.9 read each codebase and wrote an MCP server for it: 7 tools for plant A and 4 for plant B. Endpoints that release, delete, adjust stock or administer were never given to Synapse, so they are not tools.

A Claude agent asks both servers and answers with a quantity, lots, bins and an arrival time. Each number points to the tool call it came from. A separate oracle in plain SQL checks the answer. In the final evaluation 40 of 40 runs passed. So did 12 of 12 runs on four questions written after the prompt was frozen.

For the live update, plant B adds a quality-hold endpoint. One synapse build --discover takes plant B from 4 tools to 5, with the same server file and client config. The same question then returns 180 units instead of 360, because one lot is on hold.

You can ask the agent yourself, with no key, at https://shortage-bridge.sasateguh.com/ask.

All data is fictional. Built with Claude Code. The video voice is a clone of my own.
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
