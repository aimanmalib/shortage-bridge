# How AI is used in Shortage Bridge

This file states plainly where AI is part of this Vibe-a-thon with 2nd Brain Labs entry. Every claim here can be checked
against the repository and its commit history.

## Tools

- **Claude Code** with Anthropic's Claude models wrote the code, tests, scripts and documentation, run by the author's own
  build pipeline.
- **Synapse CLI** (`synapse build --local --auto --smart-names`) generates the two MCP servers from the two plant systems,
  including the tool names and descriptions. In local mode it calls Anthropic's API with the key in your own `.env`. Its
  telemetry is switched off (`SYNAPSE_TELEMETRY=0`).
- **The agent itself** calls Anthropic's Messages API. The model and its settings are in `config/agent.toml`; every run
  records which model answered and how many tokens it used.
- **The demo video's voice** is an AI clone of the author's own voice (ElevenLabs), reading the script in
  `video/skrip.json`. The closing card of the video says so. The pictures in the video are real screenshots of the
  viewer and real terminal output, captured by `video/tangkap.py`.

## What is not AI

- The oracle that decides whether an answer is right (`eval/oracle.py`) is plain SQL on the two databases. No model is
  involved in scoring.
- The terminal recordings in `docs/media/` are real runs captured with asciinema and converted with agg. They are not
  edited.

## What a person did

- Decided to enter this hackathon, and set the standing rules the build pipeline works under.
- Listens to the demo video before it is submitted.
- Decides what is published and submits the entry.

## What the pipeline did without a person

- Read the participant guide, proposed the idea and the track, and wrote the product requirements.
- Started the build, wrote every commit, and ran the evaluation.

## Data

All plants, parts, work orders, lots and numbers in this repository are fictional. No real company, part number or customer
data is used.
