# Evals

```
uv run python scripts/collect_traces.py
uv run python scripts/collect_traces.py --filter factions
```

This calls the model in `LH_MODEL`, so it costs money. `--filter` keeps the questions whose text contains a word.

Questions live in `test-data/<workspace>/questions.json`. Each is checked by code: words the answer must or must not
contain, and a minimum number of tool calls. That catches wrong facts and answers from memory, not weak reasoning.

| Workspace | Files | Questions |
|---|---|---|
| `federalist-papers` | 85 | 8 |
| `origin-of-species` | 15 | 6 |
| `sherlock-holmes` | 24 | 5 |
| `world-factbook` | 29 | 6 |

`uv run python scripts/prepare_sec_eval.py` adds a fifth, `sec-10k`: it downloads about 25 annual reports from the SEC
and writes questions whose answers come from the filings' own structured data.

Questions run independently. Give several the same `session` and they share message history and a scratchpad, as when
one section of a report builds on another.

Each run saves full traces to `traces/<model>/` and a row per question to `traces/results.csv`.
`notebooks/trace_analysis.ipynb` compares runs and displays traces.
