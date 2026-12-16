# A Simple LLM Harness

A minimal agent loop for exploring document workspaces with tool-calling LLMs.
The model gets one tool — `run_python` — which executes code in a sandboxed
Docker container with read-only access to workspace files. No framework,
no vector database, no retrieval pipeline.

## Setup

```
uv sync
cp .env.example .env   # set LH_MODEL and LH_WORKSPACE
uv run python -m llm_harness
```

Requires Docker (the sandbox image builds automatically on first use).

## Architecture

```
src/llm_harness/

  agent.py        Agent loop — calls LLM, executes tools, yields events
  sandbox.py      Docker container execution
  tools.py        Tool definitions and dispatch
  host_tools.py   Caller-registered tools that run on the host
  image_view.py   view_image host tool: show the model an image or a crop
  page_images.py  Input file or folder → page images (images, PDF, TIFF, bundles)
  page_bundle.py  Read a page bundle's manifest
  file_kinds.py   Detect a file's type from its content
  usage.py        Token counts from a response (cached, cache writes, reasoning, images)
  pricing.py      Price token counts at OpenRouter's published rates
  image_tokens.py Image input tokens per provider, from the image's size
  estimate.py     Dry cost estimate of a planned agent run
  prompt.py       System prompt assembly
  telemetry.py    Trace and turn dataclasses
  trace_viewer.py Render traces as HTML
  types.py        Event types
  display.py      Terminal output
```

## Images and host tools

The sandbox mounts the workspace read-only at `/workspace`, the
scratchpad at `/scratchpad`, and, when `run_agent_loop(output_dir=...)`
is given, a writable `/output` for files the caller collects.

Callers can register their own tools with
`run_agent_loop(host_tools=[HostTool(...)])`. A host tool runs on the
host and may return images (`ToolResult(text, images)`). Images are sent
in a user message after the turn's tool results rather than inside them,
because some providers accept only text in a tool result.

`view_image_tool(mounts)` is one such tool: the model names an image by
its sandbox path, optionally with a crop box and a size, and sees it.
`collect_pages(source, out_dir)` turns a file or folder (JPEG, PNG,
HEIC, WebP, GIF, BMP, multi-page TIFF, PDF, or a page bundle) into PNG
pages, detecting types by content and reporting anything else as
skipped.

## Tokens and cost

Every turn of a trace records prompt, completion, cached, cache-write and
reasoning tokens, and the cost the provider reported. Image tokens are
part of the prompt tokens. `pricing.fetch_openrouter_rate_card()` fetches
today's rates (free, no key) and records when; `price_trace(trace, card)`
recomputes a run's cost from its tokens, to check the bill.
`estimate.estimate_agent_run(plan, rates, image_tokens)` prices a planned
run before any model is called, with and without prompt caching; the
image-token formulas and their sources are in `image_tokens.py`.

## Eval

```
uv run python scripts/collect_traces.py
uv run python scripts/collect_traces.py --filter highest-revenue
```

Questions are defined in `test-data/<workspace>/questions.json`, measured
with code-based assertions. Categories test general capabilities:

| Category | Capability | Example |
|---|---|---|
| `single_fact` | Look up one value | Amazon's net income in FY 2025 |
| `single_doc` | Read one document | Federalist No. 10 on factions |
| `multi_doc` | Synthesize across files | Highest revenue in dataset |
| `comparison` | Compare two things | JPMorgan Chase vs UnitedHealth |
| `enumeration` | Search and list | Countries in Africa |
| `cross_reference` | Find connections between data points | Tension between Federalist 10 and 51 |
| `anomaly_detection` | Spot what's unusual | GDP vs human development outlier |
| `trend_synthesis` | Describe trajectory with causes | Watson's evolving characterization of Holmes |
| `cited_analysis` | Make claims and cite evidence | Darwin's weakest rebuttal by modern standards |
| `analysis` | Open-ended analytical commentary | Occupancy trend for exec summary |

Questions run independently by default. Questions in the same **session**
share message history and scratchpad, so the model builds on prior
exploration instead of starting fresh. This supports two use cases:

- **Standalone questions** — each gets a clean conversation (the common case
  for factual retrieval and document Q&A).
- **Session questions** — a sequence of questions that share context, useful
  when generating related sections of a report where earlier analysis
  informs later commentary.

Sessions are defined per-question in `questions.json` via the `session`
field. Questions without a session run standalone.

Traces save as JSON in `traces/<model>/` with CSV in `traces/results.csv`.
`notebooks/trace_analysis.ipynb` provides run-over-run dashboards and an
interactive trace viewer.

### Test data

- `federalist-papers` — 85 files, political philosophy
- `origin-of-species` — 15 files, natural science
- `sherlock-holmes` — 24 files, fiction
- `world-factbook` — 29 files, structured country data
- `sec-10k` — ~25 files, SEC 10-K annual filings (generated)

## Development

```
uv run pytest
uv run ruff check .
uv run mypy src/
```

Integration tests make real API calls and are opt-in:

```
uv run pytest -m integration tests/test_retrieval_grounding.py   # needs LH_MODEL
LH_VISION_MODELS=openrouter/anthropic/claude-haiku-5.5,openrouter/openai/gpt-6-luna \
    uv run pytest -m integration tests/test_image_view_providers.py
```
