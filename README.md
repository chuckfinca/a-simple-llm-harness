# A Simple LLM Harness

An agent loop that answers questions about a folder of documents. The model gets one tool, `run_python`,
and reads the files by writing code. The passages it quotes are then checked against the files. There is no vector
database and no chunking.

Ask it something on [appsimple.io](https://appsimple.io), or
[read why it works this way](https://appsimple.io/portfolio/llm-harness).

## Use it

```python
from pathlib import Path

from llm_harness.agent import run_agent_loop
from llm_harness.citations import process_citations
from llm_harness.prompt import build_system_prompt
from llm_harness.tools import TOOL_DEFINITIONS

workspace = Path("test-data/federalist-papers").resolve()
system = build_system_prompt(base_prompt="Answer from the documents.", workspace=workspace)

run = run_agent_loop(
    model="...",  # any LiteLLM model that can call tools
    messages=[
        {"role": "system", "content": system},
        {"role": "user", "content": "What does Federalist No. 10 argue about factions?"},
    ],
    tools=TOOL_DEFINITIONS,
    workspace=workspace,
)
for event in run:
    print(event)  # each tool call, its result, then the answer with tokens and cost

answer, sources = process_citations(run.trace.answer, workspace)
```

The model cites inline, and `process_citations` turns each citation into a footnote and checks it. Given one real
quote and one invented one, `sources` says which is which:

| quote | matched | line |
|---|---|---|
| Liberty is to faction what air is to fire | `True` | 66 |
| Political parties are the lifeblood of a republic | `False` | `None` |

## Run it

You need [uv](https://docs.astral.sh/uv/), Docker, and an API key for your model's provider.

```
git clone https://github.com/chuckfinca/a-simple-llm-harness
cd a-simple-llm-harness
uv sync
cp .env.example .env
uv run python -m llm_harness
```

In `.env`, set your key, `LH_MODEL`, `LH_WORKSPACE` (try `test-data/federalist-papers`), and add a line for
`LH_SYSTEM_PROMPT`, such as `LH_SYSTEM_PROMPT="Answer from the documents."` The sandbox image builds on first use.

## Good to know

- **The model's code runs in a container** with no network, a read-only view of your documents, 512 MB of memory and
  30 seconds per call. Pass `sandbox_fn` to run it somewhere else.
- **A matched quote is not a proven claim.** Five consecutive words in common count as a match, and a short quote that
  spans a line break in the file can be missed.
- **It trades speed for reading.** An answer takes several model calls, up to 30 by default.
- The terminal app shows raw citations; checking them is up to the code that calls the loop.

`uv run pytest -m "not integration"` runs the tests, which need Docker but no key. [Evals](docs/evals.md) ask real models 25
questions about four sets of public-domain texts. The reading behind the design is in [docs/research](docs/research).

[MIT](LICENSE)
