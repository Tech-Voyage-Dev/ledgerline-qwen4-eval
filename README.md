# Ledgerline: a long coding eval for Qwen4-35B-A3B on a self-hosted engine

One long, original coding task (about 10K prompt tokens) that the model must
solve in a single file, scored by 296 hidden tests across 8 weighted categories.
The harness talks to any OpenAI-compatible endpoint, so you can point it at your
Sushi server and run the same thing against other engines for comparison. Refer to this article, https://techvoyage.dev/article/qwen4-35b-a3b-on-mac-studio-m5-max, for more information.

## What the task tests

The model implements **Ledgerline**, a reactive spreadsheet engine whose rules
are invented for this eval, so it can't be answered from memory of Excel:

| Category (weight) | What it probes |
|---|---|
| Values, refs and display (10) | careful reading of input rules and number formatting |
| Parser and precedence (15) | tokenizer + grammar with traps (`-2^2 = -4`, `2^3^2`, `1<2<3`, `%`) |
| Evaluation semantics (15) | coercion tables, mixed-type comparison, left-to-right error rules |
| Functions (15) | 20 functions incl. lazy `IF`, `COUNTIF` criteria, `VLOOKUP`, half-away `ROUND` on `repr` |
| Dependencies and cycles (15) | static dependency graph, topological recompute with exact `recalc_count`, SCC cycle detection |
| Row insert/delete rewriting (12) | rewriting references in formula text while preserving everything else |
| Undo, redo, transactions (10) | history semantics, rollback, structural undo |
| Robustness and performance (8) | 20,000-cell chains without `RecursionError`, sparse handling of `A1:Z1000000` |

Scores are 0–100. The reference solution scores 100. Partial credit is per test,
so weaker models still produce a meaningful number and a category profile.

## Folder layout

```
task/TASK.md                    the spec (this is the prompt)
task/public_tests/              17 public tests, shown to the model
hidden_tests/                   296 hidden tests + manifest.json (never show these)
harness/run_eval.py             the runner (standard library only)
harness/mock_server.py          fake endpoint for a dry run
harness/make_manifest.py        only needed if you edit the tests
reference/ledgerline.py         reference solution (never show this)
```

## Requirements

Python 3.10+ and pytest (`python3 -m pip install pytest`). Nothing else.

## Run it against Sushi

```bash
export SUSHI_API_KEY='your-key'
python3 harness/run_eval.py \
  --base-url http://<mac-studio-host>:<port>/v1 \
  --model qwen4-35b-a3b \
  --label sushi \
  --samples 3 --repair-rounds 2 --max-tokens 32768
```

* `--model` must be whatever id your server exposes (`curl -H "Authorization: Bearer $SUSHI_API_KEY" <base-url>/models`).
* Defaults are `--temperature 0.6 --top-p 0.95`; set them to whatever the model
  card recommends for coding.
* `--thinking on|off` sends `chat_template_kwargs.enable_thinking`. Servers that
  ignore it are fine. `--extra-body '{"top_k": 20}'` passes anything else through.
* A complete answer is usually 900–1,500 lines of Python. With thinking on, give
  it at least 32K output tokens or the code gets cut off (the report counts
  responses that hit `max_tokens`).

## What you get

Each run writes `results/<label>_<timestamp>/`:

* `report.md`: mean, spread, best/worst, first-attempt vs final score, pass rate
  per category, and speed (prompt tokens, completion tokens, time to first token,
  decode tok/s, request time).
* `summary.json`: everything, including the names of failed hidden tests.
* `sample_NN/round_N/`: raw response, reasoning (if the server streams it), the
  extracted `ledgerline.py`, and the test output.

## Single shot vs repair rounds

* `--repair-rounds 0` (the default) measures one-shot ability.
* With `--repair-rounds N`, if the public tests fail, the model gets the pytest
  output and tries again, up to N times. Only public test output is fed back;
  hidden tests are never revealed. The gap between first-attempt and final score
  shows how well it debugs from feedback.

## Comparing engines

Run identical settings against each endpoint and only change `--base-url` and
`--label`:

```bash
for engine in sushi=http://host:PORT1/v1 omlx=http://host:PORT2/v1 dankattn=http://host:PORT3/v1; do
  python3 harness/run_eval.py --label "${engine%%=*}" --base-url "${engine#*=}" \
    --model qwen4-35b-a3b --samples 5 --seed 1
done
```

`--seed 1` gives sample N the seed N, so each engine sees the same seeds (if it
honours them). Use `--concurrency 1` when you care about decode speed:
concurrent requests on one machine slow each other down. Raise it (Sushi handles
up to 4) when you only want scores faster.

Engines often run different quantisations, which can genuinely move the score.
With only 1–2 samples, though, differences are mostly sampling noise, so use 5+
samples before reading anything into a gap. A consistent gap usually points to a
quantisation, chat template or sampling difference.

## Agentic mode

To test the model inside an agent (Claude Code-style tools, Hermes, OpenCode…):
copy only the `task/` folder into an empty workspace, ask the agent to implement
`ledgerline.py` per `TASK.md` and make the public tests pass, then score its file:

```bash
python3 harness/run_eval.py --solution /path/to/workspace/ledgerline.py
```

Keep `hidden_tests/` and `reference/` out of any workspace the agent can read.

## Other useful commands

```bash
# The exact prompt, e.g. to paste into a chat UI
python3 harness/run_eval.py --dump-prompt prompt.md

# Dry run with the fake server (checks the whole pipeline in about a minute)
python3 harness/mock_server.py --solution reference/ledgerline.py &
python3 harness/run_eval.py --base-url http://127.0.0.1:8099/v1 --samples 2

# Confirm the hidden tests on your machine (should print 100.0/100)
python3 harness/run_eval.py --solution reference/ledgerline.py
```

## Notes

* **Running model-written code:** scoring executes the model's code through
  pytest on your machine. The test processes get a stripped environment (your API
  key is not passed in), but they are not sandboxed. Use a throwaway venv or
  user account, or a container, if that matters to you.
* **Timeouts:** each hidden test has a 10 s limit (60 s for performance tests),
  so one infinite loop costs one test, not the whole run. Override with
  `LEDGERLINE_TEST_TIMEOUT` / `LEDGERLINE_PERF_TIMEOUT`.
* **Flags:** the report flags non-standard-library imports and use of
  `eval`/`exec`/`compile` (both forbidden by the spec). They are reported, not
  penalised automatically.
* **Non-streaming mode** (`--no-stream`) can't separate prefill from decode, so
  its tok/s figure is end-to-end throughput.
