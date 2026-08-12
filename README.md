# Meeting Minutes Agent

[English](README.md) | [简体中文](README.zh-CN.md)

[![Tests](https://github.com/cendywang/meeting-minutes-agent/actions/workflows/tests.yml/badge.svg)](https://github.com/cendywang/meeting-minutes-agent/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Version](https://img.shields.io/badge/version-v0.1.0-0f766e.svg)](docs/15-v010-release-notes.md)

> **v0.1.0 Technical Preview**

A bounded, evidence-grounded Agent PoC that turns meeting transcripts into structured minutes. It is a local technical preview, not a production system.

M0 provides a configurable Context Router, `full_context` / `segmented` extraction, strict evidence validation, conservative unknown owner/date handling, one global Repair batch, and unresolved isolation. M0.5 adds a read-only local Web Demo with evidence navigation and JSON/Markdown downloads.

## Web Preview

<p align="center">
  <img src="docs/assets/02.png" alt="Meeting Minutes Agent evidence-grounded minutes result" width="100%">
  <br>
  <em>Confirmed minutes and their source evidence are shown alongside the canonical transcript.</em>
</p>

<details>
  <summary>Show input flow screenshots</summary>

  <p align="center">
    <img src="docs/assets/00.png" alt="Empty Meeting Minutes Agent input screen" width="100%">
    <br>
    <em>Paste a transcript, upload a UTF-8 TXT file, or load the built-in demo.</em>
  </p>

  <p align="center">
    <img src="docs/assets/01.png" alt="Meeting Minutes Agent input screen with built-in demo transcript" width="100%">
    <br>
    <em>The built-in fake-mode demo is ready to run without an API key.</em>
  </p>
</details>

## Quick Start

1. `python3 -m venv .venv && source .venv/bin/activate`
2. `pip install -r requirements.txt`
3. `python3 -m web.app`, then open `http://127.0.0.1:8000`

> **Web defaults to Fake mode** (`MEETING_WEB_FAKE=true`).  
> Fake uses deterministic rule stubs aimed at `mock_data/` — fine for demos and structural regression, **not** for real ASR / real meeting quality.  
> The home page badge shows `Fake mode` or `LLM mode`. To use a real model:
>
> ```bash
> MEETING_WEB_FAKE=false python3 -m web.app
> ```
>
> Configure `.env` (`OPENAI_API_KEY`, `OPENAI_BASE_URL`, `OPENAI_MODEL`, …) first. Without that, keep Fake mode and load the built-in Demo.

CLI (explicit `--fake` when you want stubs):

```bash
python3 -m pipeline.run mock_data/standup_meeting.txt --fake --out out/demo
```

The fake V2 score of `10/15` is a deterministic structural-regression result on mock data, **not real-model quality**. The recorded real V2 baseline remains `7/15`; the M1 real-model `12/15` target has not been run. This repository is not a production-grade or public-deployment solution. See [v0.1.0 release notes](docs/15-v010-release-notes.md) for scope and limits.

## Why This Project

- **Evidence-grounded**: confirmed results must contain source evidence that locates an exact transcript span.
- **Unknown stays unknown**: owner and date fields remain `null` when the transcript cannot support them.
- **Bounded repair**: at most one global Repair batch can target eligible validation failures.
- **Context-aware routing**: a configurable Router chooses `full_context` for short transcripts and `segmented` Map/Reconcile for longer ones.
- **Explicit unresolved**: unconfirmed content is isolated in `quality.unresolved`, never silently promoted or discarded.

## Agent Core

```mermaid
stateDiagram-v2
    [*] --> INGEST
    INGEST --> ANALYZE_CONTEXT
    ANALYZE_CONTEXT --> ROUTE
    ROUTE --> EXTRACT
    EXTRACT --> RECONCILE
    RECONCILE --> VALIDATE
    VALIDATE --> COMPLETE: valid
    VALIDATE --> REPAIR: eligible issue, once
    VALIDATE --> HUMAN_REVIEW: unresolved
    REPAIR --> COMPLETE: final validation passes
    REPAIR --> HUMAN_REVIEW: still unresolved
    INGEST --> FAILED: invalid input
    EXTRACT --> FAILED: all sections fail
```

## CLI Usage

The project requires Python 3. If `python` points to Python 2, use `python3` or `.venv/bin/python`.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Run one meeting in zero-cost fake mode:

```bash
python3 -m pipeline.run mock_data/standup_meeting.txt --fake --out out/demo
```

Generated outputs:

```text
out/demo/standup_meeting.minutes.md      # Human-readable final minutes
out/demo/standup_meeting.minutes.json    # Structured output for systems
out/demo/standup_meeting.trace.jsonl     # Stage timings, LLM/fake calls, token estimates
```

Inspect intermediate artifacts:

```bash
python3 -m pipeline.run mock_data/standup_meeting.txt --fake --out out/demo --debug-artifacts
```

This also creates `out/demo/standup_meeting.debug/`, containing `01_preprocess.json` through `07_final_minutes.md` and `99_trace.jsonl`.

## Web Technical Preview

M0.5 is a read-only local Web Demo. It calls the existing `AgentService` rather than duplicating the extraction flow, and deliberately does not provide editing, manual evidence, revision history, or persistence.

```bash
python3 -m web.app
```

It listens on `127.0.0.1:8000` by default. The UI supports:

- Pasting a transcript or uploading a UTF-8 `.txt` file.
- Loading `mock_data/standup_meeting.txt` as a built-in demo.
- Viewing actual Agent trace states, route, terminal state, and Repair count.
- Clicking a confirmed item's source to highlight the final `char_start` / `char_end` occurrence in the transcript.
- Viewing unresolved items separately and downloading JSON or Markdown without another Agent run.

**Reminder: `python3 -m web.app` starts in Fake mode by default.** Real mode requires `MEETING_WEB_FAKE=false` plus model env vars; without `.env`, stay on Fake and use the built-in Demo. Input is never silently truncated: the Web layer removes a UTF-8 BOM and normalizes CRLF/CR to LF, then checks the canonical text against the default 120000-character limit. Set `MEETING_WEB_MAX_TRANSCRIPT_CHARS` to change that limit; set `MEETING_WEB_PORT` to change the port.

The 30–60 second recording script and local capture guidance are in [docs/14-m05-demo-recording.md](docs/14-m05-demo-recording.md).

## Real LLM Mode

Real mode reads `.env` from the repository root. Example:

```env
OPENAI_API_KEY=...
OPENAI_BASE_URL=...
OPENAI_MODEL=...
OPENAI_TIMEOUT=90
```

You may also configure separate small and large models:

```env
MODEL_SMALL=...
MODEL_LARGE=...
REASONING_SPLIT=true
```

```bash
python3 -m pipeline.run mock_data/standup_meeting.txt --out out/demo_real
```

Real LLM output is non-deterministic; reports should be based on a fresh run with a fixed model and configuration.

## Evaluation

The three mock meetings are in `mock_data/`: `standup_meeting.txt`, `review_meeting.txt`, and `brainstorm_meeting.txt`. Each has a golden annotation. Evaluation checks structured metrics and predefined traps.

```bash
# Fake structural regression with a V1/V2 comparison
python3 -m evals.run --all --fake --compare-v1 --out out/eval_check

# Renamed-input anti-overfitting sentinel
python3 -m evals.run --all --fake --compare-v1 --sentinel --out out/eval_check_clean

# Real-model evaluation
python3 -m evals.run --all --compare-v1 --out out/eval_real_clean
```

- `evals/REPORT.md`: V1/V2 metrics, traps, costs, and failure analysis.
- `evals/SENTINEL.md`: sentinel specification for filename and meeting-ID dependence.

Latest recorded fake evaluation: V1 traps `2/15`, V2 traps `10/15`, all renamed-input sentinel cases have `trap_delta=0` and `todo_F1_delta=0.00`, and all V2 outputs pass evidence-substring validation.

Latest recorded real LLM evaluation: V1 traps `3/15`, V2 traps `7/15`, and all V2 outputs pass evidence-substring validation.

Fake mode is for structural regression only and does not represent real LLM extraction quality. Real-mode results depend on the `.env` model configuration and model stability.

## Architecture

```text
Preprocess -> Roster -> Map -> Reduce/Reconcile -> Validate -> Assemble
```

- `Preprocess`: parses title, date, and speaker labels into utterances and segments.
- `Roster`: extracts participants, aliases, and roles/responsibilities.
- `Map`: extracts candidate todos, decisions, and key points per segment.
- `Reduce/Reconcile`: deduplicates and normalizes candidates across segments, including owners and dates.
- `Validate`: checks schema and evidence, filtering output that cannot be traced to the source.
- `Assemble`: emits final JSON, Markdown, and trace output.

Core invariant: no evidence, no output. Every todo, decision, and key point must contain an exact source substring to limit hallucinations and support auditing.

## Repository Layout

```text
pipeline/      # V2 pipeline, V1 baseline, LLM wrapper, and output assembly
meeting_agent/ # Bounded Agent Core, Router, Repair, and independent export
web/           # M0.5 FastAPI/Jinja/vanilla-JavaScript read-only Demo
evals/         # Golden alignment, trap assertions, and report generation
mock_data/     # Three test meetings and golden annotations
docs/          # Architecture, contracts, specifications, evaluation protocol, and usage
requirements.txt
```

For detailed usage, see [docs/07-usage.md](docs/07-usage.md). Background and module details are in [docs/01-v1-analysis.md](docs/01-v1-analysis.md) through [docs/06-milestones.md](docs/06-milestones.md).
